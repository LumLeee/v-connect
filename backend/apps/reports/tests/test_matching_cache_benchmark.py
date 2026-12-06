r"""Opt-in real-model cache measurement, always inside Django's isolated test DB.

PowerShell, from the project root after prepare_matching_model:
    $env:MATCHING_AI_CACHE_BENCHMARK='true'
    .\.venv\Scripts\python.exe backend/manage.py test apps.reports.tests.test_matching_cache_benchmark --noinput

This is a synthetic single-process measurement, not a load/concurrency benchmark
or a test of semantic quality. CI skips it when the local model is unavailable.
"""
import ctypes
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
from unittest import skipUnless
from unittest.mock import patch

from django.conf import settings
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from apps.accounts.models import VolunteerProfile
from apps.recommendations.embeddings import MODEL_REVISION, embed_texts, reset_embedding_state
from apps.reports.matching import available_activities, rank_matches
from .test_matching_scale import MatchingScaleFixture


def peak_rss_mib():
    """Whole-process peak memory; includes Python, Django, ONNX and test fixtures."""
    if os.name == 'nt':
        class MemoryCounters(ctypes.Structure):
            _fields_ = [('cb', ctypes.c_ulong), ('PageFaultCount', ctypes.c_ulong),
                        ('PeakWorkingSetSize', ctypes.c_size_t), ('WorkingSetSize', ctypes.c_size_t),
                        ('QuotaPeakPagedPoolUsage', ctypes.c_size_t), ('QuotaPagedPoolUsage', ctypes.c_size_t),
                        ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t), ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                        ('PagefileUsage', ctypes.c_size_t), ('PeakPagefileUsage', ctypes.c_size_t)]
        counters = MemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        info = ctypes.WinDLL('psapi', use_last_error=True).GetProcessMemoryInfo
        info.argtypes = [ctypes.c_void_p, ctypes.POINTER(MemoryCounters), ctypes.c_ulong]
        info.restype = ctypes.c_int
        if not info(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            return None
        return round(counters.PeakWorkingSetSize / 1024 ** 2, 3)
    try:
        import resource
        # Linux reports KiB, macOS reports bytes.
        multiplier = 1 if os.sys.platform == 'darwin' else 1024
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * multiplier / 1024 ** 2, 3)
    except (ImportError, OSError):
        return None


@skipUnless(os.environ.get('MATCHING_AI_CACHE_BENCHMARK', '').lower() == 'true',
            'Opt in with MATCHING_AI_CACHE_BENCHMARK=true and prepare the pinned local model.')
@override_settings(MATCHING_AI_ENABLED=True, ACTIVITY_TIME_CHECKS_ENABLED=True,
                   MATCHING_AI_THREADS=2, MATCHING_AI_TIMEOUT=10,
                   MATCHING_AI_REQUEST_TIMEOUT=20, MATCHING_AI_MAX_TEXTS=256)
class MatchingCacheBenchmark(MatchingScaleFixture, APITestCase):
    def test_real_model_more_than_256_texts_cold_warm_and_persisted_cache(self):
        # SafeDiscoverRunner already checks this before creating the database.
        self.assertTrue(connection.settings_dict['NAME'].startswith('test_'))
        profile = VolunteerProfile.objects.prefetch_related('skills', 'availability').get(pk=self.source.pk)
        activities = list(available_activities().order_by('starts_at', 'id'))
        pairs = [(activity, profile) for activity in activities]
        self.assertEqual(len(pairs), 301)
        phases = []
        snapshots = []
        reset_embedding_state()

        for name in ['cold_vectors_and_model', 'warm_same_process', 'warm_persistent_after_engine_reset']:
            if name == 'warm_persistent_after_engine_reset':
                reset_embedding_state()
            with patch('apps.reports.matching.embed_texts', wraps=embed_texts) as inference:
                started = time.perf_counter()
                with CaptureQueriesContext(connection) as queries:
                    matches, metadata = rank_matches(pairs)
                elapsed = time.perf_counter() - started
            self.assertEqual(metadata['ai']['status'], 'active', metadata)
            self.assertEqual(len(matches), len(pairs))
            batches = [len(call.args[0]) for call in inference.call_args_list]
            if name == 'cold_vectors_and_model':
                self.assertGreater(sum(batches), 256)
                self.assertTrue(all(0 < count <= 256 for count in batches))
            else:
                self.assertEqual(batches, [], 'An unchanged stored source should not be encoded again.')
            snapshot = sorted([
                {'id': str(activity.pk), 'score': result['score'], 'rule_score': result['rule_score'],
                 'semantic': result['semantic'], 'components': result['components']}
                for activity, result in zip(activities, matches)
            ], key=lambda row: (-row['score'], row['id']))
            snapshots.append(snapshot)
            phases.append({'phase': name, 'elapsed_seconds': round(elapsed, 6),
                           'embedding_batches': batches, 'encoded_texts': sum(batches),
                           'sql_queries': len(queries), 'process_peak_rss_mib': peak_rss_mib()})

        self.assertEqual(snapshots[0], snapshots[1])
        self.assertEqual(snapshots[0], snapshots[2])
        output = Path(settings.BASE_DIR).parent / 'tmp' / 'matching-cache-benchmark.json'
        output.parent.mkdir(parents=True, exist_ok=True)
        report = {'timestamp_utc': datetime.now(timezone.utc).isoformat(),
                  'model': settings.MATCHING_AI_MODEL, 'revision': MODEL_REVISION,
                  'threads': 2, 'per_call_timeout_seconds': 10, 'request_soft_budget_seconds': 20,
                  'candidate_activities': len(pairs), 'distinct_source_texts': 302,
                  'all_scores_and_order_identical': True, 'phases': phases,
                  'scope': 'One process, synthetic saved test objects, ranking and cache queries; source loading excluded.',
                  'limitations': ['No production account or activity data is used.',
                                  'No concurrent load, web latency percentile or semantic quality is measured.',
                                  'Peak memory includes the full test process and does not reset between phases.',
                                  'Timing values describe this machine and run only.']}
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(f'\nReal matching cache benchmark: {output}\n' + json.dumps(report, ensure_ascii=False))
