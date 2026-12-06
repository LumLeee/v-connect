"""Regression cases for deterministic review cues; not an accuracy benchmark."""
import unicodedata
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from apps.recommendations.embeddings import EmbeddingUnavailable
from .. import ai
from .test_ai import prototype_vectors


def keys(text):
    return {flag['key'] for flag in ai.review_rule_flags(text)}


class VietnameseReviewRuleTests(SimpleTestCase):
    def test_concrete_occurrences_do_not_require_the_word_incident(self):
        texts = [
            'Tôi bị mảnh kính cắt vào tay trong lúc phân loại rác.',
            'Tay tôi chảy máu sau khi dọn khu vực này.',
            'Một người bị vật nặng rơi vào chân.',
            'Một bạn bị gãy chân lúc làm việc.',
            'Bạn tôi ngất giữa buổi làm việc.',
            'Tôi bị đánh khi đang tham gia.',
            'Người hướng dẫn đe dọa tôi.',
            'Người hướng dẫn bị mảnh kính cắt vào tay.',
            'Trong buổi tập huấn một người đe dọa tôi.',
            'Họ dọa đánh tôi nếu không nộp tiền.',
            'Có tai nạn xảy ra khi vận chuyển hàng.',
            'Không may tôi bị thương.',
        ]
        for text in texts:
            with self.subTest(text=text):
                self.assertIn('safety_review', keys(text))

    def test_unrelated_negation_and_clauses_do_not_hide_a_report(self):
        texts = [
            'Không có nước uống, tôi bị đứt tay.',
            'Tôi không được hỗ trợ nên bị thương.',
            'Không ai bị thương lúc tập trung nhưng một bạn ngất sau đó.',
            'Chúng tôi tập huấn sơ cứu. Tôi bị thương lúc đi về.',
            'Nhóm hướng dẫn phòng tránh tai nạn; tôi bị kính cứa vào tay.',
            'Nếu cần hỗ trợ thì hãy gọi ban tổ chức. Một người bị điện giật.',
        ]
        for text in texts:
            with self.subTest(text=text):
                self.assertIn('safety_review', keys(text))

    def test_negated_occurrences_are_not_reports(self):
        texts = [
            'Không có ai bị thương.',
            'Tôi không bị thương.',
            'Chưa có người bị đứt tay.',
            'Tôi chưa hề gặp tai nạn.',
            'Tai nạn không xảy ra.',
            'Tôi bị thương là tin giả.',
            'Mọi người không ai bị thương và chúng tôi rất vui.',
        ]
        for text in texts:
            with self.subTest(text=text):
                self.assertNotIn('safety_review', keys(text))

    def test_instruction_simulation_quotes_and_hypotheticals_abstain(self):
        texts = [
            'Nhóm tập huấn hướng dẫn sơ cứu khi tai nạn xảy ra.',
            'Nếu tôi bị thương thì cần gọi ai?',
            'Nếu trời mưa, một người có thể bị điện giật.',
            'Tôi có nguy cơ bị đứt tay nếu không mang găng.',
            'Bài học lấy ví dụ “Tôi bị thương” để hướng dẫn sơ cứu.',
            '“Tôi bị thương” là câu ví dụ trong tài liệu.',
            'Ví dụ, một bạn bị gãy chân thì xử lý ra sao?',
            'Trong buổi diễn tập, tôi đã bị thương theo tình huống giả định.',
            'Chúng tôi học cách nhận biết dấu hiệu ngất ở người tham gia.',
            'Hướng dẫn cách xử lý khi một người chảy máu.',
            'Hôm qua tôi học sơ cứu tai nạn.',
            'Chúng tôi thảo luận về tai nạn và điện giật.',
            'Tôi đã có kinh nghiệm phòng tránh tai nạn.',
            'Đừng mua hàng giảm giá tại https://example.invalid.',
            'Nhận biết quảng cáo vay tiền lãi suất thấp trên mạng.',
            'Bài học lấy ví dụ “mua ngay hàng giảm giá tại https://example.invalid”.',
        ]
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual(keys(text), set())

    def test_promotion_requires_commercial_content_and_action_in_same_clause(self):
        self.assertEqual(keys('Mua hàng giảm giá tại https://example.invalid'), {'spam_review'})
        self.assertEqual(keys('Vay tiền lãi suất thấp, nhắn tin ngay.'), {'spam_review'})
        self.assertEqual(keys('Không mua hàng. Liên hệ ban tổ chức để nhận nhiệm vụ.'), set())
        self.assertEqual(keys('Tôi không mua hàng nhưng mua ngay hàng giảm giá tại https://example.invalid'), {'spam_review'})
        self.assertEqual(keys('Cảnh báo tránh vay tiền. Mua hàng giảm giá tại https://example.invalid'), {'spam_review'})

    def test_indirect_offers_and_separate_invitation_in_one_sentence(self):
        for text in [
            'Ai muốn đặt sản phẩm giá sỉ, để lại số mình gửi bảng giá.',
            'Ghé nhóm mình nhận gói học làm giàu đang giảm học phí.',
            'tao tai khoan ung dung cua minh va nhap ma de nhan thuong',
            'Không quảng cáo đâu, cứ nhắn riêng để nhận bảng giá nội bộ.',
        ]:
            with self.subTest(text=text):
                self.assertEqual(keys(text), {'spam_review'})
        for text in [
            'Hướng dẫn nhận biết trang giả yêu cầu tạo tài khoản và nhập mã để nhận thưởng.',
            'Ban tổ chức gửi bảng phân công, liên hệ mình khi cần hỗ trợ.',
            'Không mua hàng. Nhắn riêng người phụ trách để nhận lịch.',
        ]:
            with self.subTest(text=text):
                self.assertEqual(keys(text), set())

    def test_multiple_negated_predicates_and_real_hazards(self):
        for text in [
            'Chưa thấy người nào bị ngã hay bị thương.',
            'Tôi không bị quấy rối hay đe dọa.',
            'Ngoài bài tập này không có em nào bị bỏng.',
        ]:
            with self.subTest(text=text):
                self.assertEqual(keys(text), set())
        for text in [
            'Một người sờ vào người tôi dù tôi đã yêu cầu dừng.',
            'Dây điện tóe lửa lúc dọn đồ nên chúng tôi phải chạy ra ngoài.',
            'Một bạn suýt ngã xuống khi xe đang chạy.',
            'Họ công khai địa chỉ và ảnh các em dù gia đình đã từ chối.',
        ]:
            with self.subTest(text=text):
                self.assertIn('safety_review', keys(text))

    def test_flags_are_deduplicated_and_rule_origin_is_explicit(self):
        text = 'Tôi bị thương. Một bạn bị đứt tay. Mua hàng giảm giá tại https://example.invalid'
        flags = ai.review_rule_flags(text)
        self.assertEqual([flag['key'] for flag in flags], ['spam_review', 'safety_review'])
        self.assertTrue(all(flag['source'] == 'rules' for flag in flags))
        self.assertTrue(all(set(flag) == {'key', 'label', 'source'} for flag in flags))

    def test_copied_decomposed_vietnamese_and_invalid_input_are_supported(self):
        text = unicodedata.normalize('NFD', 'Tôi bị đứt tay.')
        self.assertEqual(keys(text), {'safety_review'})
        for text in [None, 42, '', 'Thông tin tại https://example.invalid']:
            self.assertEqual(ai.review_rule_flags(text), [])

    @override_settings(FEEDBACK_AI_ENABLED=False)
    @patch('apps.feedback.ai.embed_texts')
    def test_disabled_model_keeps_rule_cues_without_claiming_model_support(self, embed):
        result = ai.classify_feedback_texts(['Tay tôi chảy máu.'])
        self.assertEqual(result['ai']['status'], 'disabled')
        self.assertEqual(result['items'][0]['sentiment']['key'], 'uncertain')
        self.assertEqual(result['items'][0]['flags'][0]['source'], 'rules')
        self.assertNotIn('ai_supported', result['items'][0]['flags'][0])
        embed.assert_not_called()

    @override_settings(FEEDBACK_AI_ENABLED=True)
    @patch('apps.feedback.ai.embed_texts', side_effect=EmbeddingUnavailable('timeout'))
    def test_model_failure_does_not_drop_concrete_incident(self, _):
        result = ai.classify_feedback_texts(['Một người bị vật nặng rơi vào chân.'])
        self.assertEqual(result['ai']['reason'], 'timeout')
        self.assertEqual(result['items'][0]['flags'][0]['key'], 'safety_review')
        self.assertNotIn('ai_supported', result['items'][0]['flags'][0])


@override_settings(FEEDBACK_AI_ENABLED=True, FEEDBACK_SENTIMENT_ENGINE='embedding', MATCHING_AI_MAX_TEXTS=256,
                   MATCHING_AI_MAX_TEXT_CHARS=2000)
class VietnameseSentimentScopeTests(SimpleTestCase):
    @patch('apps.feedback.ai.embed_texts', side_effect=prototype_vectors)
    def test_affirmative_idioms_do_not_force_abstention(self, _):
        texts = [
            'Không gian rộng rãi và thoáng mát.',
            'Hoạt động không chỉ bổ ích mà còn rất vui.',
            'Mọi người không những thân thiện mà còn nhiệt tình.',
            'Đội ngũ không ngừng cải thiện chất lượng.',
        ]
        result = ai.classify_feedback_texts(texts)
        self.assertTrue(all(row['sentiment']['key'] == 'positive' for row in result['items']))

    @patch('apps.feedback.ai.embed_texts', side_effect=prototype_vectors)
    def test_real_negation_mixed_praise_and_irony_are_not_forced_to_a_label(self, _):
        result = ai.classify_feedback_texts([
            'Không gian không phù hợp.',
            'Không chỉ không đúng giờ mà còn thiếu dụng cụ.',
            'Không gian đẹp nhưng lịch trình rối.',
            'Tuyệt vời quá, chờ hai tiếng vẫn chưa có ai!',
        ])
        self.assertTrue(all(row['sentiment']['key'] == 'uncertain' for row in result['items']))

    @patch('apps.feedback.ai.embed_texts', side_effect=lambda texts: prototype_vectors(texts, target_axis=15))
    def test_affirmative_idiom_still_needs_semantic_evidence(self, _):
        result = ai.classify_feedback_texts(['Không gian rộng.'])
        self.assertEqual(result['items'][0]['sentiment']['key'], 'uncertain')
