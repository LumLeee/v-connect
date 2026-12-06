"""Refresh durable matching vectors outside web requests, without a queue server."""
import math
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections, connection

from apps.recommendations import embeddings, matching_cache


class Command(BaseCommand):
    help = 'Precompute missing or stale local matching embeddings; --loop runs a polling worker.'

    def add_arguments(self, parser):
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument('--loop', action='store_true', help='Poll for source changes until interrupted.')
        mode.add_argument('--once', action='store_true', help='Process one bounded pass (default).')
        parser.add_argument('--interval', type=float, default=30,
                            help='Seconds between passes in loop mode (default: 30).')
        parser.add_argument('--batch-size', type=int, default=None,
                            help='Sources per inference call; cannot exceed MATCHING_AI_MAX_TEXTS.')
        parser.add_argument('--limit', type=int, default=512,
                            help='Maximum sources per pass (default: 512).')

    def handle(self, *args, **options):
        try:
            config = embeddings._configuration()
        except embeddings.EmbeddingUnavailable as exc:
            raise CommandError(f'Matching AI unavailable: {exc.reason}') from None
        batch_size = options['batch_size'] or min(64, config.max_texts)
        if options['batch_size'] is not None and options['batch_size'] == 0:
            raise CommandError('batch-size must be between 1 and MATCHING_AI_MAX_TEXTS.')
        if not 1 <= batch_size <= config.max_texts:
            raise CommandError('batch-size must be between 1 and MATCHING_AI_MAX_TEXTS.')
        if not 1 <= options['limit'] <= 100000:
            raise CommandError('limit must be between 1 and 100000.')
        interval = options['interval']
        if not math.isfinite(interval) or not 0 < interval <= 3600:
            raise CommandError('interval must be finite, positive and at most 3600 seconds.')
        try:
            while True:
                if not connection.in_atomic_block:
                    close_old_connections()
                sources = matching_cache.pending_sources(options['limit'])
                prepared, failed = 0, 0
                for offset in range(0, len(sources), batch_size):
                    batch = sources[offset:offset + batch_size]
                    try:
                        matching_cache.vectors_for_sources(batch, embedder=embeddings.embed_texts)
                        prepared += len(batch)
                    except embeddings.EmbeddingUnavailable as exc:
                        failed += len(batch)
                        self.stderr.write(f'Batch deferred: {exc.reason}')
                self.stdout.write(f'Matching embeddings: prepared={prepared}, deferred={failed}, selected={len(sources)}.')
                if not options['loop']:
                    return
                time.sleep(interval)
        except KeyboardInterrupt:
            self.stdout.write('Matching embedding worker stopped.')
        except embeddings.EmbeddingUnavailable as exc:
            raise CommandError(f'Matching AI unavailable: {exc.reason}') from None
