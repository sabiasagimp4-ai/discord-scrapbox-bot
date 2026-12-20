import json
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

import diary


class FakeResponse:
    def __init__(self, status_code=200, text='', json_data=None):
        self.status_code = status_code
        self.text = text
        self._json_data = json_data or {}

    def json(self):
        return self._json_data


NOW = datetime(2026, 7, 6, 0, 5, tzinfo=diary.JST)


class DiaryTitleForTests(unittest.TestCase):
    def test_formats_as_iso_date(self):
        self.assertEqual(diary.diary_title_for(NOW), '2026-07-06')


class BuildTemplateTests(unittest.TestCase):
    def test_tag_line_is_first(self):
        # タイトル（日付）の直下に #日記 タグを置く。「日記」ページの逆リンクが
        # 全日記ページの一覧として機能する
        lines = diary.build_template(NOW)
        self.assertEqual(lines[0], '#日記')

    def test_nav_line_links_prev_today_next(self):
        lines = diary.build_template(NOW)
        self.assertEqual(lines[1], '<- [2026-07-05] / [2026-07-06] / [2026-07-07] ->')

    def test_headings_and_blank_lines(self):
        lines = diary.build_template(NOW)
        self.assertEqual(lines[2:], ['', '', '【新しく知った単語】', '', '【日記】'])

    def test_month_boundary(self):
        dt = datetime(2026, 8, 1, tzinfo=diary.JST)
        self.assertEqual(diary.build_template(dt)[1], '<- [2026-07-31] / [2026-08-01] / [2026-08-02] ->')

    def test_year_boundary(self):
        dt = datetime(2027, 1, 1, tzinfo=diary.JST)
        self.assertEqual(diary.build_template(dt)[1], '<- [2026-12-31] / [2027-01-01] / [2027-01-02] ->')

    def test_leap_year_february_29(self):
        # 2028年はうるう年 → 2/29が存在する
        dt = datetime(2028, 2, 29, tzinfo=diary.JST)
        self.assertEqual(diary.build_template(dt)[1], '<- [2028-02-28] / [2028-02-29] / [2028-03-01] ->')

    def test_non_leap_year_february_28_rolls_to_march(self):
        # 2026年は平年 → 2/28の翌日は2/29ではなく3/1
        dt = datetime(2026, 2, 28, tzinfo=diary.JST)
        self.assertEqual(diary.build_template(dt)[1], '<- [2026-02-27] / [2026-02-28] / [2026-03-01] ->')


class CreateDiaryPageTests(unittest.TestCase):
    def test_creates_page_with_template_when_missing(self):
        with patch('diary.requests.get', return_value=FakeResponse(404)):
            with patch('diary.requests.post', return_value=FakeResponse(200)) as mock_post:
                status, title = diary.create_diary_page('proj', 'sid', dt=NOW)
        self.assertEqual(status, 'created')
        self.assertEqual(title, '2026-07-06')
        payload = json.loads(mock_post.call_args.kwargs['files']['import-file'][1])
        lines = payload['pages'][0]['lines']
        self.assertEqual(lines[0], '2026-07-06')
        self.assertEqual(lines[1], '#日記')
        self.assertIn('<- [2026-07-05] / [2026-07-06] / [2026-07-07] ->', lines)
        self.assertIn('【新しく知った単語】', lines)
        self.assertIn('【日記】', lines)

    def test_skips_when_page_already_exists(self):
        with patch('diary.requests.get', return_value=FakeResponse(200, json_data={'persistent': True, 'lines': [{'text': '2026-07-06'}, {'text': '#日記'}]})):
            with patch('diary.requests.post') as mock_post:
                status, title = diary.create_diary_page('proj', 'sid', dt=NOW)
        mock_post.assert_not_called()
        self.assertEqual(status, 'exists')

    def test_defaults_to_now_when_dt_omitted(self):
        with patch('diary.requests.get', return_value=FakeResponse(200, json_data={'persistent': True, 'lines': [{'text': '2026-07-06'}, {'text': '#日記'}]})) as mock_check:
            diary.create_diary_page('proj', 'sid')
        called_url = mock_check.call_args.args[0]
        self.assertRegex(called_url, r'\d{4}-\d{2}-\d{2}')

    def test_post_failure_returns_status_code(self):
        with patch('diary.requests.get', return_value=FakeResponse(404)):
            with patch('diary.requests.post', return_value=FakeResponse(403, 'forbidden')):
                status, title = diary.create_diary_page('proj', 'sid', dt=NOW)
        self.assertEqual(status, 403)

    def test_network_exception_returns_none(self):
        with patch('diary.requests.get', return_value=FakeResponse(404)):
            with patch('diary.requests.post', side_effect=Exception('timeout')):
                status, title = diary.create_diary_page('proj', 'sid', dt=NOW)
        self.assertIsNone(status)

    def test_existence_check_failure_does_not_overwrite(self):
        # 存在確認に失敗したら作成しない（既存ページを雛形で上書きしないため）
        with patch('diary.requests.get', side_effect=Exception('timeout')):
            with patch('diary.requests.post') as mock_post:
                status, title = diary.create_diary_page('proj', 'sid', dt=NOW)
        mock_post.assert_not_called()
        self.assertIsNone(status)


class FetchFailureDoesNotOverwriteTests(unittest.TestCase):
    """取得失敗を「ページが無い」と誤判定して既存日記を雛形で上書きした
    バグの回帰テスト。404以外はすべて取得失敗として書き込まない。"""

    FAILURE_STATUSES = (401, 403, 429, 500, 502, 503)

    def test_fetch_body_lines_only_404_means_missing(self):
        with patch('diary.requests.get', return_value=FakeResponse(404)):
            self.assertEqual(diary.fetch_body_lines('proj', 'sid', '2026-07-06'), (True, []))
        for status in self.FAILURE_STATUSES:
            with self.subTest(status=status):
                with patch('diary.requests.get', return_value=FakeResponse(status)):
                    self.assertEqual(
                        diary.fetch_body_lines('proj', 'sid', '2026-07-06'), (False, []))

    def test_create_diary_page_does_not_import_on_fetch_failure(self):
        for status in self.FAILURE_STATUSES:
            with self.subTest(status=status):
                with patch('diary.requests.get', return_value=FakeResponse(status)):
                    with patch('diary.requests.post') as mock_post:
                        result, title = diary.create_diary_page('proj', 'sid', dt=NOW)
                mock_post.assert_not_called()
                self.assertIsNone(result)
                self.assertEqual(title, '2026-07-06')

    def test_create_page_does_not_import_on_fetch_failure(self):
        for status in self.FAILURE_STATUSES:
            with self.subTest(status=status):
                with patch('diary.requests.get', return_value=FakeResponse(status)):
                    with patch('diary.requests.post') as mock_post:
                        result, _title = diary.create_page('proj', 'sid', 'Blender Guru', ['本文'])
                mock_post.assert_not_called()
                self.assertIsNone(result)

    def test_append_diary_entry_does_not_import_on_fetch_failure(self):
        for status in self.FAILURE_STATUSES:
            with self.subTest(status=status):
                with patch('diary.requests.get', return_value=FakeResponse(status)):
                    with patch('diary.requests.post') as mock_post:
                        result, _title = diary.append_diary_entry('proj', 'sid', '本文', dt=NOW)
                mock_post.assert_not_called()
                self.assertIsNone(result)

    def test_check_diary_written_returns_none_on_fetch_failure(self):
        # 取得失敗を「空」と扱うと催促DMが飛ぶため None で区別する
        for status in self.FAILURE_STATUSES:
            with self.subTest(status=status):
                with patch('diary.requests.get', return_value=FakeResponse(status)):
                    state, _title = diary.check_diary_written('proj', 'sid', dt=NOW)
                self.assertIsNone(state)

    def test_persistent_title_only_page_is_not_overwritten(self):
        # 本文が空でも persistent なら既存ページ。雛形で置き換えない
        existing = FakeResponse(200, json_data={
            'persistent': True, 'lines': [{'text': '2026-07-06'}]})
        with patch('diary.requests.get', return_value=existing):
            with patch('diary.requests.post') as mock_post:
                status, _title = diary.create_diary_page('proj', 'sid', dt=NOW)
        mock_post.assert_not_called()
        self.assertEqual(status, 'exists')

    def test_recheck_before_import_catches_page_created_meanwhile(self):
        # 1回目は「無い」、インポート直前の再確認で既存が見つかれば書かない
        existing = FakeResponse(200, json_data={'persistent': True, 'lines': [
            {'text': '2026-07-06'}, {'text': '【日記】'}, {'text': ' 書いた内容'}]})
        with patch('diary.requests.get', side_effect=[FakeResponse(404), existing]):
            with patch('diary.requests.post') as mock_post:
                status, _title = diary.create_diary_page('proj', 'sid', dt=NOW)
        mock_post.assert_not_called()
        self.assertEqual(status, 'exists')

    def test_recheck_failure_before_import_does_not_write(self):
        with patch('diary.requests.get', side_effect=[FakeResponse(404), FakeResponse(429)]):
            with patch('diary.requests.post') as mock_post:
                status, _title = diary.create_diary_page('proj', 'sid', dt=NOW)
        mock_post.assert_not_called()
        self.assertIsNone(status)


class BuildEntryLinesTests(unittest.TestCase):
    def test_single_line_entry(self):
        self.assertEqual(diary.build_entry_lines('今日は楽しかった'), [' 今日は楽しかった'])

    def test_multiline_entry_indents_continuation(self):
        lines = diary.build_entry_lines('1行目\n2行目')
        self.assertEqual(lines, [' 1行目', '  2行目'])

    def test_trailing_whitespace_is_stripped(self):
        self.assertEqual(diary.build_entry_lines('本文   '), [' 本文'])


class ClassifyEntryTests(unittest.TestCase):
    def test_vocab_prefix_half_width_colon(self):
        self.assertEqual(diary.classify_entry('単語:serendipity'), ('vocab', 'serendipity'))

    def test_vocab_prefix_full_width_colon(self):
        self.assertEqual(diary.classify_entry('単語：serendipity'), ('vocab', 'serendipity'))

    def test_no_prefix_is_diary(self):
        self.assertEqual(diary.classify_entry('今日は楽しかった'), ('diary', '今日は楽しかった'))

    def test_prefix_with_extra_spaces_is_trimmed(self):
        self.assertEqual(diary.classify_entry('単語:  serendipity  '), ('vocab', 'serendipity'))


class AppendDiaryEntryTests(unittest.TestCase):
    def test_appends_to_existing_page_preserving_body(self):
        existing = {'persistent': True, 'lines': [
            {'text': '2026-07-06'},
            {'text': '<- [2026-07-05] / [2026-07-06] / [2026-07-07] ->'},
            {'text': ''}, {'text': ''},
            {'text': '【新しく知った単語】'}, {'text': ''}, {'text': '【日記】'},
        ]}
        with patch('diary.requests.get', return_value=FakeResponse(200, json_data=existing)):
            with patch('diary.requests.post', return_value=FakeResponse(200)) as mock_post:
                status, title = diary.append_diary_entry('proj', 'sid', '楽しい一日だった', dt=NOW)
        self.assertEqual(status, 'appended')
        self.assertEqual(title, '2026-07-06')
        payload = json.loads(mock_post.call_args.kwargs['files']['import-file'][1])
        lines = payload['pages'][0]['lines']
        self.assertEqual(lines[0], '2026-07-06')
        self.assertIn('【日記】', lines)  # 既存の雛形部分が保持されている
        self.assertEqual(lines[-1], ' 楽しい一日だった')

    def test_trailing_blank_lines_from_fetch_are_trimmed_before_append(self):
        # Scrapbox取得結果の末尾に空行が残っていても、追記のたびに空行が増えない
        existing = {'persistent': True, 'lines': [
            {'text': '2026-07-06'}, {'text': '【日記】'}, {'text': ' 既存エントリ'}, {'text': ''}, {'text': ''},
        ]}
        with patch('diary.requests.get', return_value=FakeResponse(200, json_data=existing)):
            with patch('diary.requests.post', return_value=FakeResponse(200)) as mock_post:
                diary.append_diary_entry('proj', 'sid', '新しいエントリ', dt=NOW)
        lines = json.loads(mock_post.call_args.kwargs['files']['import-file'][1])['pages'][0]['lines']
        self.assertEqual(lines[-2:], [' 既存エントリ', ' 新しいエントリ'])

    def test_creates_page_with_template_when_missing_then_appends(self):
        with patch('diary.requests.get', return_value=FakeResponse(404)):
            with patch('diary.requests.post', return_value=FakeResponse(200)) as mock_post:
                status, title = diary.append_diary_entry('proj', 'sid', '初めての投稿', dt=NOW)
        self.assertEqual(status, 'appended')
        payload = json.loads(mock_post.call_args.kwargs['files']['import-file'][1])
        lines = payload['pages'][0]['lines']
        self.assertEqual(lines[0], '2026-07-06')
        self.assertIn('【日記】', lines)
        self.assertEqual(lines[-1], ' 初めての投稿')

    def test_multiline_message_is_appended_correctly(self):
        with patch('diary.requests.get', return_value=FakeResponse(404)):
            with patch('diary.requests.post', return_value=FakeResponse(200)) as mock_post:
                diary.append_diary_entry('proj', 'sid', '1行目\n2行目', dt=NOW)
        lines = json.loads(mock_post.call_args.kwargs['files']['import-file'][1])['pages'][0]['lines']
        self.assertEqual(lines[-2:], [' 1行目', '  2行目'])

    def test_vocab_section_inserts_before_diary_heading(self):
        existing = {'persistent': True, 'lines': [
            {'text': '2026-07-06'},
            {'text': '【新しく知った単語】'}, {'text': ' 既存単語'},
            {'text': '【日記】'}, {'text': ' 既存日記'},
        ]}
        with patch('diary.requests.get', return_value=FakeResponse(200, json_data=existing)):
            with patch('diary.requests.post', return_value=FakeResponse(200)) as mock_post:
                status, title = diary.append_diary_entry('proj', 'sid', 'serendipity', section='vocab', dt=NOW)
        self.assertEqual(status, 'appended')
        lines = json.loads(mock_post.call_args.kwargs['files']['import-file'][1])['pages'][0]['lines']
        # 単語はScrapboxのリンク記法 [ ] で囲まれ、クリックで単語ごとのページを開ける
        self.assertEqual(lines, [
            '2026-07-06', '【新しく知った単語】', ' 既存単語', ' [serendipity]', '【日記】', ' 既存日記',
        ])

    def test_vocab_section_falls_back_to_append_when_heading_missing(self):
        existing = {'persistent': True, 'lines': [{'text': '2026-07-06'}, {'text': '本文のみ'}]}
        with patch('diary.requests.get', return_value=FakeResponse(200, json_data=existing)):
            with patch('diary.requests.post', return_value=FakeResponse(200)) as mock_post:
                diary.append_diary_entry('proj', 'sid', 'serendipity', section='vocab', dt=NOW)
        lines = json.loads(mock_post.call_args.kwargs['files']['import-file'][1])['pages'][0]['lines']
        self.assertEqual(lines[-1], ' [serendipity]')

    def test_diary_section_is_not_wrapped_in_brackets(self):
        # 【日記】欄はこれまで通りプレーンテキストのまま（単語欄のみ[]で囲む）
        with patch('diary.requests.get', return_value=FakeResponse(404)):
            with patch('diary.requests.post', return_value=FakeResponse(200)) as mock_post:
                diary.append_diary_entry('proj', 'sid', '今日は楽しかった', section='diary', dt=NOW)
        lines = json.loads(mock_post.call_args.kwargs['files']['import-file'][1])['pages'][0]['lines']
        self.assertEqual(lines[-1], ' 今日は楽しかった')

    def test_get_failure_returns_none_without_post(self):
        with patch('diary.requests.get', side_effect=Exception('timeout')):
            with patch('diary.requests.post') as mock_post:
                status, title = diary.append_diary_entry('proj', 'sid', 'テキスト', dt=NOW)
        mock_post.assert_not_called()
        self.assertIsNone(status)

    def test_post_failure_returns_status_code(self):
        with patch('diary.requests.get', return_value=FakeResponse(404)):
            with patch('diary.requests.post', return_value=FakeResponse(500)):
                status, title = diary.append_diary_entry('proj', 'sid', 'テキスト', dt=NOW)
        self.assertEqual(status, 500)

    def test_defaults_to_now_when_dt_omitted(self):
        with patch('diary.requests.get', return_value=FakeResponse(404)) as mock_get:
            with patch('diary.requests.post', return_value=FakeResponse(200)):
                diary.append_diary_entry('proj', 'sid', 'テキスト')
        called_url = mock_get.call_args.args[0]
        self.assertRegex(called_url, r'\d{4}-\d{2}-\d{2}')


class HasEntriesTests(unittest.TestCase):
    def test_fresh_template_has_no_entries(self):
        self.assertFalse(diary.has_entries(diary.build_template(NOW)))

    def test_empty_body_has_no_entries(self):
        self.assertFalse(diary.has_entries([]))

    def test_diary_entry_counts_as_written(self):
        body = diary.build_template(NOW) + [' 今日は楽しかった']
        self.assertTrue(diary.has_entries(body))

    def test_vocab_entry_counts_as_written(self):
        body = list(diary.build_template(NOW))
        diary._insert_before_heading(body, diary.DIARY_HEADING, [' [serendipity]'])
        self.assertTrue(diary.has_entries(body))

    def test_whitespace_only_lines_are_not_entries(self):
        self.assertFalse(diary.has_entries(['   ', '\t', '']))

    def test_nav_line_of_any_date_is_not_an_entry(self):
        self.assertFalse(diary.has_entries(['<- [2028-02-28] / [2028-02-29] / [2028-03-01] ->']))

    def test_indented_headings_are_still_template(self):
        # Scrapbox上でインデントされていても見出しは雛形の一部
        self.assertFalse(diary.has_entries([' 【日記】', ' #日記']))


class CheckDiaryWrittenTests(unittest.TestCase):
    def test_template_only_page_is_empty(self):
        existing = {'persistent': True, 'lines': [{'text': '2026-07-06'}] + [
            {'text': line} for line in diary.build_template(NOW)
        ]}
        with patch('diary.requests.get', return_value=FakeResponse(200, json_data=existing)):
            state, title = diary.check_diary_written('proj', 'sid', dt=NOW)
        self.assertEqual((state, title), ('empty', '2026-07-06'))

    def test_page_with_entry_is_written(self):
        existing = {'persistent': True, 'lines': [
            {'text': '2026-07-06'}, {'text': '【日記】'}, {'text': ' 今日は楽しかった'},
        ]}
        with patch('diary.requests.get', return_value=FakeResponse(200, json_data=existing)):
            state, _ = diary.check_diary_written('proj', 'sid', dt=NOW)
        self.assertEqual(state, 'written')

    def test_missing_page_is_empty(self):
        with patch('diary.requests.get', return_value=FakeResponse(404)):
            state, title = diary.check_diary_written('proj', 'sid', dt=NOW)
        self.assertEqual((state, title), ('empty', '2026-07-06'))

    def test_non_persistent_page_is_empty(self):
        with patch('diary.requests.get', return_value=FakeResponse(200, json_data={'persistent': False})):
            state, _ = diary.check_diary_written('proj', 'sid', dt=NOW)
        self.assertEqual(state, 'empty')

    def test_network_failure_returns_none_not_empty(self):
        # 通信失敗を「空」と扱うと、書いてあるのに催促DMが飛んでしまう
        with patch('diary.requests.get', side_effect=Exception('timeout')):
            state, title = diary.check_diary_written('proj', 'sid', dt=NOW)
        self.assertIsNone(state)
        self.assertEqual(title, '2026-07-06')

    def test_defaults_to_now_when_dt_omitted(self):
        with patch('diary.requests.get', return_value=FakeResponse(404)) as mock_get:
            diary.check_diary_written('proj', 'sid')
        self.assertRegex(mock_get.call_args.args[0], r'\d{4}-\d{2}-\d{2}')


class ParsePageEntryTests(unittest.TestCase):
    def test_title_only(self):
        self.assertEqual(diary.parse_page_entry('ページ:Blender Guru'), ('Blender Guru', ''))

    def test_full_width_colon_is_accepted(self):
        self.assertEqual(diary.parse_page_entry('ページ：Blender Guru'), ('Blender Guru', ''))

    def test_body_starts_from_the_second_line(self):
        title, body = diary.parse_page_entry('ページ:Blender Guru\nチュートリアルが分かりやすい\n続き')
        self.assertEqual(title, 'Blender Guru')
        self.assertEqual(body, 'チュートリアルが分かりやすい\n続き')

    def test_plain_text_is_not_a_page_entry(self):
        self.assertEqual(diary.parse_page_entry('今日は暑い'), (None, '今日は暑い'))

    def test_vocab_entry_is_not_a_page_entry(self):
        self.assertEqual(diary.parse_page_entry('単語:serendipity'), (None, '単語:serendipity'))

    def test_missing_title_returns_empty_string_not_none(self):
        # None（該当なし）と '' （ページ名が空）は呼び出し側で区別する必要がある
        self.assertEqual(diary.parse_page_entry('ページ:'), ('', ''))


class CreatePageTests(unittest.TestCase):
    @staticmethod
    def _page(lines):
        return FakeResponse(200, json_data={'persistent': True, 'lines': [{'text': line} for line in lines]})

    def test_new_page_is_created_with_the_body(self):
        with patch('diary.requests.get', return_value=FakeResponse(404)):
            with patch('diary.requests.post', return_value=FakeResponse(200)) as mock_post:
                status, title = diary.create_page('proj', 'sid', 'Blender Guru', ['チュートリアル'])
        self.assertEqual(status, 'created')
        self.assertEqual(title, 'Blender Guru')
        payload = json.loads(mock_post.call_args.kwargs['files']['import-file'][1])
        self.assertEqual(payload['pages'][0]['lines'], ['Blender Guru', 'チュートリアル'])

    def test_existing_page_is_appended_to_not_overwritten(self):
        # インポートAPIはページ全体を置き換えるため、既存の本文を残さないと消える
        with patch('diary.requests.get', return_value=self._page(['Blender Guru', '前からある行'])):
            with patch('diary.requests.post', return_value=FakeResponse(200)) as mock_post:
                status, title = diary.create_page('proj', 'sid', 'Blender Guru', ['あとから足す行'])
        self.assertEqual(status, 'appended')
        payload = json.loads(mock_post.call_args.kwargs['files']['import-file'][1])
        self.assertEqual(payload['pages'][0]['lines'], ['Blender Guru', '前からある行', 'あとから足す行'])

    def test_trailing_blank_lines_are_collapsed_before_appending(self):
        with patch('diary.requests.get', return_value=self._page(['Blender Guru', '本文', '', ''])):
            with patch('diary.requests.post', return_value=FakeResponse(200)) as mock_post:
                diary.create_page('proj', 'sid', 'Blender Guru', ['追記'])
        payload = json.loads(mock_post.call_args.kwargs['files']['import-file'][1])
        self.assertEqual(payload['pages'][0]['lines'], ['Blender Guru', '本文', '追記'])

    def test_fetch_failure_does_not_write(self):
        # 既存本文が読めないまま書くと、書いてあった内容を消してしまう
        with patch('diary.requests.get', side_effect=Exception('network error')):
            with patch('diary.requests.post') as mock_post:
                status, title = diary.create_page('proj', 'sid', 'Blender Guru', ['本文'])
        self.assertIsNone(status)
        mock_post.assert_not_called()

    def test_write_failure_returns_the_status_code(self):
        with patch('diary.requests.get', return_value=FakeResponse(404)):
            with patch('diary.requests.post', return_value=FakeResponse(500)):
                status, title = diary.create_page('proj', 'sid', 'Blender Guru', ['本文'])
        self.assertEqual(status, 500)

    def test_write_exception_returns_none(self):
        with patch('diary.requests.get', return_value=FakeResponse(404)):
            with patch('diary.requests.post', side_effect=Exception('network error')):
                status, title = diary.create_page('proj', 'sid', 'Blender Guru', ['本文'])
        self.assertIsNone(status)


class PromptForTests(unittest.TestCase):
    def test_same_day_always_gives_the_same_prompt(self):
        # 催促が再送されてもお題が変わらないこと（日付から決定的に選んでいること）
        first = diary.prompt_for(datetime(2026, 7, 6))
        second = diary.prompt_for(datetime(2026, 7, 6, 23, 59))
        self.assertEqual(first, second)
        self.assertIn(first, diary.DIARY_PROMPTS)

    def test_consecutive_days_give_different_prompts(self):
        prompts = [diary.prompt_for(datetime(2026, 7, day)) for day in range(1, 11)]
        self.assertEqual(len(set(prompts)), len(diary.DIARY_PROMPTS))

    def test_cycles_through_all_prompts(self):
        # ローテーションが一巡すること（特定のお題だけ永久に出ない、が無いこと）
        prompts = {diary.prompt_for(datetime(2026, 7, 1) + timedelta(days=i)) for i in range(30)}
        self.assertEqual(prompts, set(diary.DIARY_PROMPTS))


class LinkablePageTitlesTests(unittest.TestCase):
    def test_excludes_date_pages(self):
        # 日記ページ自身をリンク化しても意味が無い
        self.assertEqual(diary.linkable_page_titles(['2026-07-06', 'serendipity']), ['serendipity'])

    def test_excludes_diary_tag_page(self):
        # 「日記」は本文に頻出するため、全部リンクになると読めなくなる
        self.assertEqual(diary.linkable_page_titles(['日記', 'Blender']), ['Blender'])

    def test_excludes_empty_titles(self):
        self.assertEqual(diary.linkable_page_titles(['', 'Blender']), ['Blender'])

    def test_keeps_pages_that_merely_contain_a_date(self):
        titles = diary.linkable_page_titles(['2026-07-06の展示'])
        self.assertEqual(titles, ['2026-07-06の展示'])


class SplitSectionsTests(unittest.TestCase):
    def test_splits_vocab_and_diary(self):
        body = diary.build_template(NOW)
        body.insert(body.index(diary.DIARY_HEADING), ' [serendipity]')
        body.append(' 展示に行った')
        self.assertEqual(
            diary.split_sections(body),
            {'vocab': [' [serendipity]'], 'diary': [' 展示に行った']},
        )

    def test_template_only_is_empty(self):
        self.assertEqual(diary.split_sections(diary.build_template(NOW)), {'vocab': [], 'diary': []})

    def test_lines_without_headings_count_as_diary(self):
        self.assertEqual(diary.split_sections(['#日記', '手書きの本文']), {'vocab': [], 'diary': ['手書きの本文']})


class VocabWordsTests(unittest.TestCase):
    def test_strips_link_brackets(self):
        self.assertEqual(diary.vocab_words([' [serendipity]', ' 素の単語']), ['serendipity', '素の単語'])


class PlainTextTests(unittest.TestCase):
    def test_unwraps_page_links(self):
        self.assertEqual(diary.plain_text(' 今日は[Blender Guru]を見た'), '今日はBlender Guruを見た')

    def test_gyazo_image_becomes_camera(self):
        self.assertEqual(diary.plain_text('  [https://i.gyazo.com/abc.jpg]'), '📷')

    def test_other_urls_suppress_embeds(self):
        self.assertEqual(diary.plain_text('[https://example.com]'), '<https://example.com>')

    def test_decoration_is_removed(self):
        self.assertEqual(diary.plain_text('[* 大事]'), '大事')


class CollectRecallTests(unittest.TestCase):
    TODAY = datetime(2026, 9, 29, 8, 0, tzinfo=diary.JST)

    def _run(self, pages, titles=None, fetch_ok=True):
        def fake_fetch(project, sid, title):
            return (fetch_ok, pages.get(title, []))
        with patch('diary.name_linker.fetch_all_page_titles', return_value=(True, titles or list(pages))), \
                patch.object(diary, 'fetch_body_lines', side_effect=fake_fetch) as mock_fetch:
            result = diary.collect_recall('p', 'sid', self.TODAY)
        return result, mock_fetch

    def test_collects_memories_and_words(self):
        pages = {
            '2026-09-22': ['#日記', diary.VOCAB_HEADING, ' [ephemeral]', diary.DIARY_HEADING, ' 7日前の出来事'],
            '2026-08-30': ['#日記', diary.VOCAB_HEADING, ' [serendipity]', diary.DIARY_HEADING],
        }
        (ok, memories, words), _ = self._run(pages)
        self.assertTrue(ok)
        self.assertEqual(memories, [('7日前', '2026-09-22', [' 7日前の出来事'])])
        self.assertEqual(words, [
            ('7日前', '2026-09-22', 'ephemeral'),
            ('30日前', '2026-08-30', 'serendipity'),
        ])

    def test_other_days_are_ignored(self):
        # 昨日・1年前などは対象外。存在しないページも取りに行かない
        pages = {'2026-09-28': [' 昨日'], '2025-09-29': [' 1年前'], '2026-09-22': []}
        (_, memories, words), mock_fetch = self._run(pages)
        mock_fetch.assert_called_once_with('p', 'sid', '2026-09-22')
        self.assertEqual((memories, words), ([], []))

    def test_template_only_day_is_not_a_memory(self):
        (ok, memories, words), _ = self._run({'2026-09-22': diary.build_template(self.TODAY)})
        self.assertEqual((ok, memories, words), (True, [], []))

    def test_page_list_failure(self):
        with patch('diary.name_linker.fetch_all_page_titles', return_value=(False, [])):
            self.assertEqual(diary.collect_recall('p', 'sid', self.TODAY), (False, [], []))

    def test_body_fetch_failure(self):
        # 一部だけ欠けた内容で送ると「その日は書いていない」と誤解させる
        (ok, memories, words), _ = self._run({'2026-09-22': []}, fetch_ok=False)
        self.assertEqual((ok, memories, words), (False, [], []))


class ConcurrentEditGuardTests(unittest.TestCase):
    """インポート直前の再読込で同時編集を検知し、上書きしない。"""

    def _page(self, *lines):
        return FakeResponse(200, json_data={'persistent': True, 'lines': [
            {'text': '2026-07-06'}] + [{'text': line} for line in lines]})

    def test_append_rebuilds_on_fresh_body_when_page_changed(self):
        # 1回目と再読込で本文が違ったら、新しい本文に追記して送る
        before = self._page('【日記】', ' 既存')
        after = self._page('【日記】', ' 既存', ' 同時編集')
        with patch('diary.requests.get', side_effect=[before, after, after, after]):
            with patch('diary.requests.post', return_value=FakeResponse(200)) as mock_post:
                status, _ = diary.append_diary_entry('proj', 'sid', '追記', dt=NOW)
        self.assertEqual(status, 'appended')
        lines = json.loads(mock_post.call_args.kwargs['files']['import-file'][1])['pages'][0]['lines']
        self.assertEqual(lines[-3:], [' 既存', ' 同時編集', ' 追記'])

    def test_append_aborts_when_recheck_fetch_fails(self):
        before = self._page('【日記】', ' 既存')
        with patch('diary.requests.get', side_effect=[before, FakeResponse(500)]):
            with patch('diary.requests.post') as mock_post:
                status, _ = diary.append_diary_entry('proj', 'sid', '追記', dt=NOW)
        mock_post.assert_not_called()
        self.assertIsNone(status)

    def test_create_page_aborts_when_recheck_fetch_fails(self):
        with patch('diary.requests.get', side_effect=[FakeResponse(404), FakeResponse(401)]):
            with patch('diary.requests.post') as mock_post:
                status, _ = diary.create_page('proj', 'sid', 'Blender Guru', ['本文'])
        mock_post.assert_not_called()
        self.assertIsNone(status)


if __name__ == '__main__':
    unittest.main()
