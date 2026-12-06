"""Offline advisory sentiment and topic analysis, never automatic moderation."""
import hashlib
import json
import math
import re
import unicodedata
from collections import Counter

from django.conf import settings
from django.utils import timezone

from apps.recommendations.embeddings import (
    EMBEDDING_DIMENSIONS, MODEL_NAME, MODEL_REVISION, EmbeddingUnavailable,
    embed_texts, normalized_vectors,
)
from . import sentiment as sentiment_model

# Selected on V4 development data, before evaluating its frozen holdout.
SENTIMENT_POLICY = {
    'version': 'embedding_then_distilled_v1',
    'minimum_score': .5, 'minimum_margin': .25,
    'preserve_embedding_labels': True,
}

SENTIMENT_LABELS = {
    'positive': 'Tích cực', 'neutral': 'Trung tính',
    'negative': 'Cần cải thiện', 'uncertain': 'Chưa rõ',
}
# Fixed before evaluating the independent Vietnamese fixture. These examples are
# semantic reference points, not training data or probabilities.
SENTIMENT_PROTOTYPES = {
    'positive': (
        'Tôi rất hài lòng với hoạt động tình nguyện này, mọi người hỗ trợ rất tốt.',
        'Chương trình bổ ích và ý nghĩa, ban tổ chức thân thiện, tôi muốn tham gia lại.',
        'Cảm ơn đội ngũ đã chuẩn bị chu đáo, tôi có một trải nghiệm tuyệt vời.',
    ),
    'neutral': (
        'Tôi tham gia hoạt động vào buổi sáng và ra về sau khi kết thúc chương trình.',
        'Nhóm tập trung tại địa điểm, nhận nhiệm vụ rồi thực hiện theo kế hoạch.',
        'Chương trình gồm phần hướng dẫn, thực hành và tổng kết cuối buổi.',
    ),
    'negative': (
        'Tôi không hài lòng với hoạt động này, khâu tổ chức kém và cần cải thiện.',
        'Tôi thất vọng vì chương trình lộn xộn, thiếu hỗ trợ và làm mất thời gian.',
        'Trải nghiệm rất tệ, chuẩn bị thiếu chu đáo và tôi không muốn tham gia lại.',
    ),
}
TOPIC_PROTOTYPES = {
    'organization': ('Tổ chức và hướng dẫn', (
        'Ban tổ chức phân công nhiệm vụ, hướng dẫn người tham gia và điều phối nhóm.',
        'Cách tổ chức chương trình và sự hỗ trợ của điều phối viên.',
    )),
    'schedule': ('Lịch trình', (
        'Chương trình bắt đầu trễ, thay đổi thời gian và cần thông báo lịch trình rõ hơn.',
        'Thời gian tập trung, thời lượng làm việc và giờ kết thúc hoạt động.',
    )),
    'resources': ('Dụng cụ và hậu cần', (
        'Cần chuẩn bị dụng cụ, vật tư, găng tay, nước uống và đồ ăn cho người tham gia.',
        'Phương tiện di chuyển, địa điểm và trang thiết bị phục vụ hoạt động.',
    )),
    'communication': ('Giao tiếp và phối hợp', (
        'Mọi người giao tiếp thân thiện, phối hợp làm việc và trao đổi thông tin trong nhóm.',
        'Thông báo cho người tham gia rõ ràng và giải đáp thắc mắc kịp thời.',
    )),
    'safety': ('An toàn', (
        'Cần bảo đảm an toàn, sơ cứu khi tai nạn và bảo vệ người tham gia khỏi nguy hiểm.',
        'Trang bị bảo hộ và hướng dẫn phòng tránh rủi ro trong quá trình hoạt động.',
    )),
    'impact': ('Ý nghĩa và kết quả', (
        'Hoạt động giúp ích cộng đồng, mang lại kết quả thiết thực và tạo trải nghiệm ý nghĩa.',
        'Tôi học được kỹ năng mới và mong muốn tiếp tục đóng góp cho cộng đồng.',
    )),
}
FLAG_PROTOTYPES = {
    'safety_review': ('Cần xem lại phản ánh về an toàn', (
        'Trong hoạt động có người bị thương hoặc gặp tai nạn, cần người phụ trách kiểm tra.',
        'Tôi bị quấy rối, đe dọa hoặc cảm thấy mất an toàn khi tham gia.',
    )),
    'spam_review': ('Cần xem lại nội dung quảng cáo', (
        'Mua hàng khuyến mãi, vay tiền lãi suất thấp, nhấn đường link để nhận thưởng ngay.',
        'Đây là quảng cáo bán hàng, liên hệ số điện thoại và truy cập website để mua sản phẩm.',
    )),
}
SAFE_REASONS = {
    'disabled', 'configuration', 'dependencies_missing', 'model_missing',
    'model_invalid', 'busy', 'timeout', 'invalid_input', 'batch_too_large',
    'invalid_output', 'inference_failed',
}
LIMITATIONS = [
    'Nhãn được gợi ý bằng độ tương đồng với câu mẫu; đây không phải mô hình phân loại cảm xúc đã huấn luyện riêng.',
    'Độ tương đồng không phải xác suất đúng. Phủ định, mỉa mai và nội dung có nhiều ý cần người đọc kiểm tra.',
    'Nội dung được trích từ phản hồi trong phạm vi đã chọn; không tự ẩn phản hồi hoặc thay đổi dữ liệu.',
    'Không có cờ cảnh báo không có nghĩa là phản hồi không chứa sự cố hoặc quảng cáo; vẫn cần đọc nội dung gốc.',
]
_NEGATION = re.compile(r'\b(không|chưa|chẳng|chả|khỏi|đâu có|không hề)\b', re.I)
_MIXED = re.compile(r'\b(nhưng|tuy nhiên|mặc dù|dù vậy|tuy vậy)\b', re.I)
_INCIDENT = re.compile(
    r'\b(?:bị thương|tai nạn|quấy rối|đe dọa|mất an toàn|lừa đảo|'
    r'chảy máu|rỉ máu|đứt tay|đứt chân|rách da|rách tay|rách chân|'
    r'gãy (?:tay|chân|xương)|trật khớp|bong gân|bỏng|ngất|bất tỉnh|'
    r'khó thở|đau ngực|điện giật|giật điện|sàm sỡ|sờ (?:vào )?người|xô ngã|dọa (?:đánh|giết)|'
    r'suýt (?:ngã|té|bị thương)|'
    r'(?:kính|dao|mảnh sành)\s+(?:cứa|cắt|đâm)|'
    r'bị(?:\s+\w+){0,4}\s+(?:cứa|cắt|đâm|rơi|đè|kẹp|kẹt)'
    r'(?:\s+\w+){0,3}\s+(?:tay|chân|đầu|người)|'
    r'bị (?:đánh|đâm|hành hung|cưỡng ép|ép chuyển tiền|ép nộp tiền)|'
    r'(?:trượt chân|té|ngã)\s+(?:ngã|đập|xuống|vào))\b', re.I)
_COMMERCIAL = re.compile(r'\b(mua|bán|vay tiền|cho vay|khuyến mãi|giảm giá|nhận thưởng|trúng thưởng|kiếm tiền|đầu tư)\b', re.I)
_COMMERCIAL_ACTION = re.compile(r'https?://|www\.|\b(liên hệ|nhắn tin|gọi ngay|đăng ký ngay|chốt đơn|mua ngay|inbox|zalo|lãi suất|hoa hồng)\b|\d+\s*%|\b\d{9,11}\b', re.I)
# These cues deliberately ask for human review. They are neither a diagnosis
# nor a classifier trained on feedback. Scope matters: an unrelated "không" or
# a safety lesson must not erase a separate report of an actual injury.
_PERSON = re.compile(
    r'\b(?:tôi|mình|em|chúng tôi|chúng em|bạn tôi|bạn ấy|anh ấy|chị ấy|'
    r'(?:một|có)\s+(?:người|bạn|anh|chị|em)|tình nguyện viên|'
    r'người tham gia|người hướng dẫn|người phụ trách|điều phối viên|'
    r'thành viên|đồng đội|tay tôi|chân tôi|bạn\s+\w+)\b', re.I)
_OCCURRENCE = re.compile(
    r'\b(?:đã xảy ra|vừa xảy ra|xảy ra lúc|xảy ra khi|xảy ra trong|'
    r'đã có|vừa có|thực sự|thật sự|hôm qua|sáng nay|chiều nay|tối qua)\b', re.I)
_NEGATED_PREFIX = re.compile(
    r'\b(?:không|chưa|chẳng|chả)(?:\s+(?:hề|từng|có|ai|người|bạn|nào|'
    r'bị|gặp|thấy|ghi nhận|trường hợp|sự cố|bất kỳ|một|là|em|tôi|mình|'
    r'hay|hoặc|và|ngã|quấy rối|đe dọa|bị thương))*\s*$', re.I)
_NEGATED_SUFFIX = re.compile(
    r'^\s*(?:đã\s+)?(?:không|chưa)(?:\s+(?:hề|từng))?\s+'
    r'(?:xảy ra|có thật|được ghi nhận)|^\s+(?:là\s+)?(?:không đúng|tin giả)', re.I)
_HYPOTHETICAL = re.compile(
    r'\b(?:nếu|giả sử|giả định|giả dụ|trong trường hợp|lỡ|có thể|có nguy cơ|'
    r'sẽ|suýt|sắp)\b', re.I)
_INSTRUCTION = re.compile(
    r'\b(?:tập huấn|diễn tập|phòng tránh|đề phòng|minh họa|ví dụ|'
    r'tình huống giả định|bài học|bài giảng|tài liệu|khuyến cáo|'
    r'cách xử lý|nhận biết|dấu hiệu|hướng dẫn|mô phỏng|đóng vai|'
    r'học (?:cách|về|sơ cứu)|thực hành sơ cứu|tìm hiểu|'
    r'(?:đọc|nghe|nói|thảo luận) về)\b', re.I)
_ADVICE = re.compile(
    r'\b(?:đừng|chớ|không nên|không được|hãy tránh|cần tránh|cẩn thận|'
    r'cảnh báo|phòng tránh|nhận biết|minh họa|ví dụ|bài học|bài giảng)\b', re.I)
_CONTRAST = re.compile(r'\b(?:nhưng|tuy nhiên|dù vậy|tuy vậy|sau đó)\b', re.I)
_CLAUSE_BOUNDARY = re.compile(
    r',|\b(?:và|còn|đồng thời)\s+(?=(?:tôi|mình|em|chúng tôi|một|có|'
    r'bạn|anh|chị|tình nguyện viên|người tham gia)\b)', re.I)
REVIEW_RULES_VERSION = 'vietnamese_review_v3'


def _uncertain_sentiment_language(text):
    # These affirmative constructions and the noun "không gian" do not negate
    # an assessment. Removing them only permits the model's usual thresholds;
    # it never supplies or reverses a sentiment label.
    text = unicodedata.normalize('NFC', text)
    text = re.sub(r'\bkhông\s+(?:gian|chỉ|những|ngừng)\b', '', text, flags=re.I)
    return bool(_NEGATION.search(text) or _MIXED.search(text))


def _clauses(text):
    """Yield short predicates and their immediate sentence context.

    Keep the context for examples/conditionals that introduce a later clause,
    but discard it at a contrast or a new sentence. Unicode normalization also
    supports Vietnamese text pasted with decomposed accents.
    """
    text = unicodedata.normalize('NFC', text)
    for sentence in re.split(r'[.!?;\n]+', text):
        for segment in _CONTRAST.split(sentence):
            prefix = ''
            for clause in _CLAUSE_BOUNDARY.split(segment):
                if clause.strip():
                    yield clause, prefix
                    prefix += clause + ' '


def _negated(before, after=''):
    # "Không may tôi bị thương" reports an injury, unlike "không ai bị thương".
    before = re.sub(r'\bkhông may\b', '', before, flags=re.I)
    return bool(_NEGATED_PREFIX.search(before) or _NEGATED_SUFFIX.search(after))


def _reported_incident(clause, prior):
    for incident in _INCIDENT.finditer(clause):
        before, after = clause[:incident.start()], clause[incident.end():]
        if _negated(before, after):
            continue
        if re.search(r'^[\s”"\']*(?:chỉ\s+)?là\s+(?:một\s+)?(?:câu|ví dụ|tình huống|nội dung minh họa)\b', after, re.I):
            continue
        # A hypothetical antecedent can govern a following comma-separated
        # clause. A subsequent independent sentence/contrast is checked afresh.
        if _HYPOTHETICAL.search(before) or _HYPOTHETICAL.search(prior):
            continue
        # A person's title or an event's setting does not make the incident a
        # lesson: "Người hướng dẫn đe dọa tôi" is still a report to review.
        context = re.sub(r'\bngười\s+hướng dẫn\b|\b(?:trong|sau)\s+(?:buổi\s+)?tập huấn\b',
                         '', prior + before, flags=re.I)
        instruction = _INSTRUCTION.search(context)
        # "Trong buổi tập huấn tôi đã bị ..." can report a real event; quoted
        # examples and simulations still abstain even if they contain "đã".
        example = re.search(r'\b(?:diễn tập|minh họa|ví dụ|giả định|bài học|bài giảng|tài liệu|mô phỏng|đóng vai)\b', context, re.I)
        happened = re.search(r'\b(?:đã|vừa|thực sự|thật sự)\s+(?:bị|gặp|xảy ra)\b', clause, re.I)
        if instruction and (example or not happened):
            continue
        if _PERSON.search(before) or _PERSON.search(after[:65]) or _OCCURRENCE.search(clause):
            return True
        # A report need not use "tôi": "Có tai nạn xảy ra khi thu gom rác".
        if re.search(r'\b(?:có|gặp)\s*$', before, re.I) or re.search(r'^\s+(?:xảy ra|khiến|làm)\b', after, re.I):
            return True
    return False


def _fold(text):
    return ''.join(c for c in unicodedata.normalize('NFD', text.lower().replace('đ', 'd'))
                   if not unicodedata.combining(c))


def _commercial_solicitation(clause, prior):
    # Couple offers and invitations within one sentence/contrast segment. This
    # includes indirect promotions and unaccented Vietnamese, not just URLs.
    context = prior + clause
    folded = _fold(context)
    offer = re.search(r'\b(?:gia (?:si|noi bo)|giam (?:gia|hoc phi)|chot don|'
                      r'vay (?:nhanh|tien)|giai ngan|hoa hong|nhan thuong|kiem tien|'
                      r'lam giau|ma (?:doi qua|giam gia)|nhap ma)\b', folded)
    invitation = re.search(r'\b(?:nhan (?:tin|rieng)|tim minh|ghe nhom|xem gian hang|'
                           r'de lai.{0,35}(?:cham|so|tin)|gui bang gia|tao tai khoan|'
                           r'nhap ma|dang ky ho)\b', folded)
    commercial = _COMMERCIAL.search(context) or offer
    action = _COMMERCIAL_ACTION.search(context) or invitation
    if not commercial or not action:
        return False
    if (_ADVICE.search(context) or _INSTRUCTION.search(context)
            or re.search(r'\b(?:neu|gia su|gia dinh|vi du|canh bao|khong nen)\b', folded)):
        return False
    return not (_negated(context[:commercial.start()]) or _negated(context[:action.start()])
                or re.search(r'\b(?:khong|chua)\s+(?:he\s+)?(?:mua|ban|vay|nhap ma|tao tai khoan)\b', folded))


def _reported_hazard(clause, prior):
    context = prior + clause
    hazard = re.search(r'\b(?:dây điện tóe lửa|bốc cháy|bén (?:lửa|vào)|'
                       r'cửa (?:xe|sau) chưa đóng)\b', clause, re.I)
    if hazard and not (_negated(clause[:hazard.start()]) or _HYPOTHETICAL.search(context)
                       or _INSTRUCTION.search(context)):
        return True
    # An actual disclosure against consent is a review cue, not an inference
    # that the author broke a law. Quoted teaching examples still abstain.
    return bool(re.search(r'\b(?:đăng|chia sẻ|công khai)\b.{0,140}\b(?:ảnh|địa chỉ|số điện thoại)\b', context, re.I)
                and re.search(r'\b(?:từ chối|không đồng ý|chưa cho phép)\b', context, re.I)
                and not (_INSTRUCTION.search(context) or _HYPOTHETICAL.search(context)))


def review_rule_flags(text):
    """Transparent review cues, independent of the model and never a verdict."""
    if not isinstance(text, str):
        return []
    clauses = list(_clauses(text))
    found = {
        'spam_review': any(_commercial_solicitation(clause, prior) for clause, prior in clauses),
        'safety_review': any(_reported_incident(clause, prior) or _reported_hazard(clause, prior)
                             for clause, prior in clauses),
    }
    return [{'key': key, 'label': FLAG_PROTOTYPES[key][0], 'source': 'rules'}
            for key in ('spam_review', 'safety_review') if found[key]]


def _metadata(status, reason=None):
    return {'status': status, 'reason': reason,
            'model': MODEL_NAME if status == 'active' else None,
            'revision': MODEL_REVISION if status == 'active' else None}


def _dot(left, right):
    return max(-1.0, min(1.0, sum(a * b for a, b in zip(left, right))))


def _chunks(text, max_chars=350):
    """Word-aware spans sized below the encoder's short token window."""
    words = str(text).strip().split()
    chunks, current = [], ''
    for word in words:
        if len(word) > max_chars:
            if current:
                chunks.append(current)
                current = ''
            chunks.extend(word[index:index + max_chars] for index in range(0, len(word), max_chars))
        elif current and len(current) + len(word) + 1 > max_chars:
            chunks.append(current)
            current = word
        else:
            current = f'{current} {word}'.strip()
    if current:
        chunks.append(current)
    return chunks or ['Không có nội dung.']


def _sample(chunks, limit):
    if len(chunks) <= limit:
        return chunks
    if limit == 1:
        return [chunks[0]]
    return [chunks[round(index * (len(chunks) - 1) / (limit - 1))] for index in range(limit)]


def _unknown(text=''):
    return {'sentiment': {'key': 'uncertain', 'similarity': None, 'margin': None},
            'topics': [], 'flags': review_rule_flags(text)}


def _pool(vectors):
    values = [sum(vector[index] for vector in vectors) for index in range(EMBEDDING_DIMENSIONS)]
    norm = math.hypot(*values)
    if not math.isfinite(norm) or norm <= 0:
        raise EmbeddingUnavailable('invalid_output')
    return [value / norm for value in values]


def _classify_embedding_texts(texts):
    """Return advisory labels for text only, with a single truthful batch status."""
    if not isinstance(texts, (list, tuple)):
        return {'ai': _metadata('fallback', 'invalid_input'), 'items': [], 'truncated': False}
    if not texts:
        return {'ai': _metadata('not_applicable'), 'items': [], 'truncated': False}
    if any(not isinstance(text, str) or not text.strip() for text in texts):
        return {'ai': _metadata('fallback', 'invalid_input'),
                'items': [_unknown(text if isinstance(text, str) else '') for text in texts],
                'truncated': False}
    fallback = {'ai': _metadata('fallback', 'inference_failed'),
                'items': [_unknown(text) for text in texts], 'truncated': False}
    if not getattr(settings, 'FEEDBACK_AI_ENABLED', True):
        fallback['ai'] = _metadata('disabled', 'disabled')
        return fallback
    try:
        references = list(dict.fromkeys(
            [text for examples in SENTIMENT_PROTOTYPES.values() for text in examples]
            + [text for _, examples in TOPIC_PROTOTYPES.values() for text in examples]
            + [text for _, examples in FLAG_PROTOTYPES.values() for text in examples]))
        maximum = int(getattr(settings, 'MATCHING_AI_MAX_TEXTS', 256))
        if maximum < len(references) + len(texts):
            raise EmbeddingUnavailable('batch_too_large')
        per_text = max(1, min(6, (maximum - len(references)) // len(texts)))
        char_limit = min(350, int(getattr(settings, 'MATCHING_AI_MAX_TEXT_CHARS', 2000)))
        if char_limit < 1 or any(not isinstance(text, str) or not text.strip() for text in texts):
            raise EmbeddingUnavailable('invalid_input')
        all_chunks = [_chunks(text[:2000], max_chars=char_limit) for text in texts]
        chunks = [_sample(parts, per_text) for parts in all_chunks]
        truncated = any(len(original) > len(selected) or len(text) > 2000
                        for original, selected, text in zip(all_chunks, chunks, texts))
        inputs = list(dict.fromkeys(references + [part for parts in chunks for part in parts]))
        vectors = normalized_vectors(embed_texts(inputs), len(inputs))
        lookup = dict(zip(inputs, vectors))
        rows = []
        for text, parts in zip(texts, chunks):
            pooled = _pool([lookup[part] for part in parts])
            similarities = {key: max(_dot(pooled, lookup[example]) for example in examples)
                            for key, examples in SENTIMENT_PROTOTYPES.items()}
            order = sorted(similarities, key=lambda key: (-similarities[key], key))
            top, second = order[:2]
            best, margin = similarities[top], similarities[top] - similarities[second]
            # A semantic encoder does not reliably understand logical negation or
            # mixed praise/criticism. Explicit abstention is safer than a label.
            uncertain = best < .38 or margin < .04 or _uncertain_sentiment_language(text)
            sentiment = {'key': 'uncertain' if uncertain else top, 'source': 'embedding',
                         'model': MODEL_NAME, 'revision': MODEL_REVISION,
                         'similarity': round(best * 100, 1), 'margin': round(margin * 100, 1)}
            topic_scores = {key: max(_dot(pooled, lookup[example]) for example in examples)
                            for key, (_, examples) in TOPIC_PROTOTYPES.items()}
            best_topic = max(topic_scores.values())
            topics = [{'key': key, 'label': TOPIC_PROTOTYPES[key][0]}
                      for key in sorted(topic_scores, key=lambda key: (-topic_scores[key], key))
                      if topic_scores[key] >= .48 and topic_scores[key] >= best_topic - .06][:2]
            flags = review_rule_flags(text)
            # Keep rule cues transparent even if the semantic model is weak or
            # unavailable. Model support is separate from the review decision.
            for key, (_, examples) in FLAG_PROTOTYPES.items():
                score = max(_dot(pooled, lookup[example]) for example in examples)
                for flag in flags:
                    if flag['key'] == key:
                        flag['ai_supported'] = score >= .45
            rows.append({'sentiment': sentiment, 'topics': topics, 'flags': flags})
        return {'ai': _metadata('active'), 'items': rows, 'truncated': truncated}
    except EmbeddingUnavailable as exc:
        reason = exc.reason if exc.reason in SAFE_REASONS else 'inference_failed'
        fallback['ai'] = _metadata('disabled' if reason == 'disabled' else 'fallback', reason)
    except Exception:
        # Never return model errors, file paths, or user content in an error.
        pass
    return fallback


def classify_feedback_texts(texts):
    """Keep established embedding labels; resolve abstentions conservatively.

    Failure of the dedicated classifier retains the embedding result. Failure
    of embeddings retains the existing manual fallback and deterministic cues.
    Neither a score nor the aggregate status implies a human-verified label.
    """
    result = _classify_embedding_texts(texts)
    result['method'] = ('local_embedding_prototypes_v1' if result['ai']['status'] == 'active'
                        else 'manual_review_v1')
    if getattr(settings, 'FEEDBACK_SENTIMENT_ENGINE', 'embedding') != 'onnx':
        return result
    metadata = sentiment_model.engine_status()
    result['sentiment_model'] = metadata
    if result['ai']['status'] != 'active':
        return result
    try:
        # Run the same bounded snapshot, including preserved labels, so the
        # evaluation and per-row provenance describe the actual deployed path.
        predictions = sentiment_model.classify_texts(texts)
        sentiment_model.validated_rows(predictions, len(result['items']))
        for row, prediction in zip(result['items'], predictions):
            label = row['sentiment']
            scores = prediction['scores']
            ordered = sorted(scores, key=lambda key: (-scores[key], key))
            top, second = ordered[:2]
            score, margin = scores[top], scores[top] - scores[second]
            if prediction['truncated']:
                # Do not force an opinion when only the start of a long review
                # was seen. Expose incomplete coverage to the caller.
                result['truncated'] = True
                continue
            if (label['key'] == 'uncertain' and score >= SENTIMENT_POLICY['minimum_score']
                    and margin >= SENTIMENT_POLICY['minimum_margin']):
                row['sentiment'] = {'key': top, 'similarity': None, 'margin': None,
                                    'source': 'sentiment_classifier',
                                    'model': sentiment_model.MODEL_NAME,
                                    'revision': sentiment_model.MODEL_REVISION,
                                    'model_score': round(score, 6), 'model_margin': round(margin, 6)}
        result['sentiment_model'] = {**metadata, 'status': 'active', 'reason': None}
        result['policy'] = dict(SENTIMENT_POLICY)
        result['method'] = 'local_embedding_then_distilled_v1'
    except sentiment_model.SentimentUnavailable as exc:
        result['sentiment_model'] = {**metadata, 'status': 'fallback',
                                     'reason': exc.reason if exc.reason in SAFE_REASONS else 'inference_failed'}
    except Exception:
        result['sentiment_model'] = {**metadata, 'status': 'fallback', 'reason': 'inference_failed'}
    return result


def feedback_source_fingerprint(entries, filters=None):
    rows = sorted((str(entry.pk if hasattr(entry, 'pk') else entry.id), entry.content,
                   entry.rating, str(entry.created_at), bool(getattr(entry, 'is_hidden', False)))
                  for entry in entries)
    source = json.dumps({'rows': rows, 'filters': filters or {}}, ensure_ascii=False,
                        sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(source.encode('utf-8')).hexdigest()


def analyze_feedback_entries(entries, activity_id=None, filters=None, total_count=None, fingerprint=None):
    """Analyze an already-authorized, bounded snapshot. Does not write to DB."""
    entries = list(entries)
    total = len(entries) if total_count is None else total_count
    try:
        limit = int(getattr(settings, 'FEEDBACK_AI_MAX_ITEMS', 40))
        if not 1 <= limit <= 80:
            raise ValueError
    except (TypeError, ValueError):
        limit = 40
    selected = entries[:limit]
    classified = classify_feedback_texts([entry.content for entry in selected])
    active = classified['ai']['status'] == 'active'
    sentiments = Counter(row['sentiment']['key'] for row in classified['items'])
    topics, reviews, analyzed_entries = {}, [], []
    for entry, row in zip(selected, classified['items']):
        identifier = str(entry.pk if hasattr(entry, 'pk') else entry.id)
        analyzed_entries.append({'feedback_id': identifier, 'content': entry.content[:2000],
                                 'sentiment': {**row['sentiment'], 'label': SENTIMENT_LABELS[row['sentiment']['key']]},
                                 'flags': row['flags']})
        for topic in row['topics']:
            group = topics.setdefault(topic['key'], {**topic, 'count': 0, 'feedback_ids': []})
            group['count'] += 1
            group['feedback_ids'].append(identifier)
        if row['flags'] or row['sentiment']['key'] == 'uncertain':
            label = ' · '.join(flag['label'] for flag in row['flags']) or 'Cần đọc lại nội dung'
            reviews.append({'feedback_id': identifier, 'content': entry.content[:400], 'label': label,
                            'source': 'rules' if row['flags'] else ('ai' if active else 'manual'),
                            'flags': row['flags'],
                            'reason': 'Quy tắc nhận diện từ ngữ cần xem lại; người phụ trách cần kiểm tra, đây không phải kết luận vi phạm.' if row['flags']
                            else ('Nội dung chưa rõ, có phủ định hoặc nhiều ý; AI chưa gán nhãn.' if active
                                  else 'Chưa có phân tích AI; vui lòng đọc và đánh giá thủ công.')})
    # A small extractive digest keeps every word attributable to an actual source.
    # Select examples from different suggested sentiments; never synthesize facts.
    examples, seen = [], set()
    if active:
        for entry, row in zip(selected, classified['items']):
            key = row['sentiment']['key']
            if key not in seen:
                identifier = str(entry.pk if hasattr(entry, 'pk') else entry.id)
                quote = entry.content[:280]
                examples.append({'feedback_id': identifier, 'quote': quote})
                seen.add(key)
            if len(examples) == 3:
                break
    truncated = total > len(selected) or classified['truncated']
    limits = list(LIMITATIONS)
    if classified.get('sentiment_model', {}).get('status') == 'active':
        limits[0] = 'Nhãn kết hợp so sánh với câu mẫu và bộ phân loại cảm xúc riêng chạy tại máy chủ; điểm mô hình không phải xác suất đúng.'
        limits.append('Bộ phân loại đa ngôn ngữ chưa được huấn luyện riêng trên phản hồi tiếng Việt của hệ thống. Người quản lý có thể xác nhận hoặc sửa nhãn; nhãn sửa không tự huấn luyện lại AI.')
    elif classified.get('sentiment_model'):
        limits.append('Bộ phân loại cảm xúc riêng chưa khả dụng; đang dùng cách so sánh với câu mẫu.')
    if truncated:
        limits.append('Phạm vi lớn hoặc nội dung dài: chỉ phân tích phần mẫu được giới hạn; kết quả không đại diện toàn bộ phản hồi.')
    if not active and selected:
        limits.append('Mô hình chưa tạo được phân tích; các phản hồi được để ở trạng thái Chưa rõ để xem thủ công.')
    return {
        'method': classified['method'],
        'sentiment_model': classified.get('sentiment_model'), 'policy': classified.get('policy'),
        'review_rules_version': REVIEW_RULES_VERSION,
        'ai': classified['ai'], 'generated_at': timezone.now().isoformat(),
        'source_fingerprint': fingerprint or feedback_source_fingerprint(entries, filters),
        'scope': {'activity_id': str(activity_id) if activity_id else None,
                  'feedback_count': total, 'analyzed_count': len(selected),
                  'truncated': truncated, 'filters': filters or {}},
        'summary': {'text': '\n'.join(example['quote'] for example in examples),
                    'source_feedback_ids': [example['feedback_id'] for example in examples],
                    'evidence': examples},
        'sentiments': [{'key': key, 'label': label, 'count': sentiments[key]}
                       for key, label in SENTIMENT_LABELS.items()],
        'topics': sorted(topics.values(), key=lambda topic: (-topic['count'], topic['key'])),
        'review_items': reviews,
        'entries': analyzed_entries,
        'limitations': limits,
    }
