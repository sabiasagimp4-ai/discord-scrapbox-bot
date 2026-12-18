import json
import re

import requests

# 既にScrapboxの記法になっている部分。この中は自動リンク化の対象から外す
# （[]の二重付与や、URL・タグの途中で切ってリンクを壊すのを防ぐ）。
_PROTECTED_RE = re.compile(r'\[[^\[\]]*\]|https?://\S+|#\S+')


def fetch_all_page_titles(project, sid):
    """プロジェクトの全ページタイトルを取得する。
    戻り値: (ok, titles)
      ok=False は途中で失敗した＝一覧が欠けていることを意味する。
      「ページが減った」と「取得できなかった」を取り違えると、新規ページ通知が
      既存ページを新規と誤認して大量に投稿してしまうため、呼び出し側で区別できるようにする。"""
    pages = []
    skip = 0
    while True:
        try:
            r = requests.get(
                f'https://scrapbox.io/api/pages/{project}',
                params={'limit': 1000, 'skip': skip},
                headers={'Cookie': f'connect.sid={sid}'},
                timeout=10,
            )
        except Exception:
            return False, pages
        if r.status_code != 200:
            return False, pages
        try:
            batch = r.json().get('pages', [])
        except Exception:
            return False, pages
        pages.extend(p['title'] for p in batch)
        if len(batch) < 1000:
            return True, pages
        skip += 1000


def load_existing_pages(project, sid):
    """全ページタイトルのリストを返す。取得に失敗した分は欠ける（完全性が要る場合は
    fetch_all_page_titles を使うこと）。"""
    return fetch_all_page_titles(project, sid)[1]


def load_alias_map(project, sid, mapping_page_title):
    """`本名 == 別名1, 別名2` 形式の行をパースして {別名: 本名} の辞書を返す"""
    if not mapping_page_title:
        return {}
    try:
        r = requests.get(
            f'https://scrapbox.io/api/pages/{project}/{requests.utils.quote(mapping_page_title)}',
            headers={'Cookie': f'connect.sid={sid}'},
            timeout=10,
        )
    except Exception:
        return {}
    if r.status_code != 200:
        return {}

    alias_map = {}
    for line in r.json().get('lines', []):
        text = line.get('text', '') if isinstance(line, dict) else line
        if '==' not in text:
            continue
        canonical, _, aliases = text.partition('==')
        canonical = canonical.strip()
        for alias in aliases.split(','):
            alias = alias.strip()
            if alias:
                alias_map[_normalize(alias)] = canonical
    return alias_map


def fetch_page_state(project, sid, title):
    """ページの存在状態と本文を取得する。戻り値: (state, body_lines, updated, error)
      state: 'exists' / 'missing' / 'error'
    「存在しない」と断定できるのは404と、200かつpersistent=Falseの場合だけ。
    それ以外の非200（401/429/5xx等）や通信・JSONパース失敗は 'error' とする。
    取得失敗を「無い」とみなしてインポートすると、既存ページ全体を
    空本文＋追記分で置き換えてしまうため、書き込み経路はこの区別を必ず使うこと。
    """
    try:
        r = requests.get(
            f'https://scrapbox.io/api/pages/{project}/{requests.utils.quote(title)}',
            headers={'Cookie': f'connect.sid={sid}'},
            timeout=10,
        )
    except Exception as e:
        return 'error', [], None, str(e)
    if r.status_code == 404:
        return 'missing', [], None, ''
    if r.status_code != 200:
        return 'error', [], None, f'ページ取得失敗（HTTP {r.status_code}）'
    try:
        data = r.json()
    except Exception as e:
        return 'error', [], None, str(e)
    if not data.get('persistent'):
        return 'missing', [], None, ''
    page_lines = [line.get('text', '') if isinstance(line, dict) else line for line in data.get('lines', [])]
    return 'exists', page_lines[1:], data.get('updated'), ''


def _recheck_unchanged(project, sid, title, state, body_lines):
    """インポート直前の再確認。初回取得時から状態・本文が変わっていたら
    (False, error) を返し、呼び出し側は書き込まない（同時編集の上書き防止）。"""
    state2, body2, _, error = fetch_page_state(project, sid, title)
    if state2 == 'error':
        return False, error
    if state2 != state or body2 != body_lines:
        return False, 'ページが同時編集されたため書き込みを中止しました'
    return True, ''


def check_page_exists(project, sid, title):
    # Scrapboxはリンクのみ存在する未作成ページでもステータス200を返すため、
    # 実際に保存済みかどうかは persistent フィールドで判定する必要がある。
    # 取得失敗時はFalse（存在しないとは断定できないので、書き込み判断には
    # fetch_page_state を使うこと）。
    return fetch_page_state(project, sid, title)[0] == 'exists'
    if r.status_code != 200:
        return False
    try:
        return bool(r.json().get('persistent', False))
    except Exception:
        return False


def add_alias(project, sid, mapping_page_title, canonical, alias):
    """表記ゆれページに `canonical == alias` を追記する。
    既存のcanonical行があれば別名を追加し、無ければ新規行を作る（既存行は削除しない）。
    戻り値: (status_code, message)
    """
    canonical = canonical.strip()
    alias = alias.strip()

    state, body_lines, _, error = fetch_page_state(project, sid, mapping_page_title)
    if state == 'error':
        return None, error
    original_body = list(body_lines)

    updated = False
    for i, text in enumerate(body_lines):
        line_canonical, sep, aliases_part = text.partition('==')
        if not sep or line_canonical.strip().lower() != canonical.lower():
            continue
        existing_aliases = [a.strip() for a in aliases_part.split(',') if a.strip()]
        if alias.lower() in (a.lower() for a in existing_aliases):
            return 200, '既に登録済みです'
        existing_aliases.append(alias)
        body_lines[i] = f'{line_canonical.strip()} == {", ".join(existing_aliases)}'
        updated = True
        break

    if not updated:
        body_lines.append(f'{canonical} == {alias}')

    ok, error = _recheck_unchanged(project, sid, mapping_page_title, state, original_body)
    if not ok:
        return None, error
    payload = json.dumps({'pages': [{'title': mapping_page_title, 'lines': [mapping_page_title] + body_lines}]})
    try:
        r2 = requests.post(
            f'https://scrapbox.io/api/page-data/import/{project}.json',
            files={'import-file': ('pages.json', payload, 'application/json')},
            headers={
                'Cookie': f'connect.sid={sid}',
                'Origin': 'https://scrapbox.io',
                'Referer': 'https://scrapbox.io',
            },
            timeout=10,
        )
    except Exception as e:
        return None, str(e)
    return r2.status_code, r2.text[:300]


def list_aliases(project, sid, mapping_page_title):
    """表記ゆれページの本文行（タイトル行を除く）をそのままリストで返す"""
    if not mapping_page_title:
        return []
    try:
        r = requests.get(
            f'https://scrapbox.io/api/pages/{project}/{requests.utils.quote(mapping_page_title)}',
            headers={'Cookie': f'connect.sid={sid}'},
            timeout=10,
        )
    except Exception:
        return []
    if r.status_code != 200:
        return []
    data = r.json()
    if not data.get('persistent'):
        return []
    lines = [line.get('text', '') if isinstance(line, dict) else line for line in data.get('lines', [])]
    return [line for line in lines[1:] if line.strip()]


def remove_alias(project, sid, mapping_page_title, canonical, alias):
    """表記ゆれページから指定の別名を削除する。別名が無くなった行は削除する。
    戻り値: (status_code, message)
    """
    canonical = canonical.strip()
    alias = alias.strip()

    state, body_lines, _, error = fetch_page_state(project, sid, mapping_page_title)
    if state == 'error':
        return None, error
    original_body = list(body_lines)

    for i, text in enumerate(body_lines):
        line_canonical, sep, aliases_part = text.partition('==')
        if not sep or line_canonical.strip().lower() != canonical.lower():
            continue
        existing_aliases = [a.strip() for a in aliases_part.split(',') if a.strip()]
        remaining = [a for a in existing_aliases if a.lower() != alias.lower()]
        if len(remaining) == len(existing_aliases):
            return 404, '登録されていない別名です'
        if remaining:
            body_lines[i] = f'{line_canonical.strip()} == {", ".join(remaining)}'
        else:
            body_lines.pop(i)
        break
    else:
        return 404, '登録されていない本名です'

    ok, error = _recheck_unchanged(project, sid, mapping_page_title, state, original_body)
    if not ok:
        return None, error
    payload = json.dumps({'pages': [{'title': mapping_page_title, 'lines': [mapping_page_title] + body_lines}]})
    try:
        r2 = requests.post(
            f'https://scrapbox.io/api/page-data/import/{project}.json',
            files={'import-file': ('pages.json', payload, 'application/json')},
            headers={
                'Cookie': f'connect.sid={sid}',
                'Origin': 'https://scrapbox.io',
                'Referer': 'https://scrapbox.io',
            },
            timeout=10,
        )
    except Exception as e:
        return None, str(e)
    return r2.status_code, r2.text[:300]


def check_connection(project, sid):
    """Scrapboxへの接続性とCookieの有効性を確認する。戻り値: (ok, message)"""
    try:
        r = requests.get(
            f'https://scrapbox.io/api/pages/{project}',
            params={'limit': 1},
            headers={'Cookie': f'connect.sid={sid}'},
            timeout=10,
        )
    except Exception as e:
        return False, str(e)
    if r.status_code == 200:
        return True, '接続OK'
    if r.status_code == 403:
        return False, 'Cookie(SCRAPBOX_SID)が期限切れの可能性があります'
    return False, f'ステータス({r.status_code})'


def resolve_name(name, pages, alias_map):
    """名前を既存ページと照合し、一致すれば Scrapbox リンク記法 [名前] に変換する"""
    normalized = _normalize(name)

    for page in pages:
        if _normalize(page) == normalized:
            return f'[{page}]'

    canonical = alias_map.get(normalized)
    if canonical:
        for page in pages:
            if _normalize(page) == _normalize(canonical):
                return f'[{page}]'
        return f'[{canonical}]'

    best_page, best_score = None, 0.0
    for page in pages:
        score = _dice_coefficient(page, name)
        if score > best_score:
            best_page, best_score = page, score
    if best_score >= 0.9:
        return f'[{best_page}]'

    return name


def _lower(s):
    """照合用の小文字化。一部の文字（İ など）は小文字化すると文字数が変わり、
    元の文字列と位置がずれてリンクを挿入する場所を誤る。そういう文字列は
    小文字化せず、大文字小文字を区別して照合する（誤リンクより取りこぼしを選ぶ）。"""
    lowered = s.lower()
    return lowered if len(lowered) == len(s) else s


def _link_segment(segment, candidates):
    """記法で保護されていない範囲について、既存ページ名に一致する部分を [ ] で囲む。
    candidates は (ページ名, 照合用に小文字化したページ名) を長い順に並べたもので、
    先に見つかった＝最も長い一致を採用する（「Blender」と「Blender Guru」なら後者）。"""
    haystack = segment.lower()
    # 小文字化で長さが変わる場合は本文を元の表記のまま照合する（ページ名側も元の表記を使う）
    case_insensitive = len(haystack) == len(segment)
    if not case_insensitive:
        haystack = segment
    out = []
    i = 0
    while i < len(segment):
        for title, title_lower in candidates:
            if haystack.startswith(title_lower if case_insensitive else title, i):
                out.append(f'[{title}]')
                i += len(title)
                break
        else:
            out.append(segment[i])
            i += 1
    return ''.join(out)


def link_known_pages(text, pages, min_length=2):
    """本文中に出てくる既存ページ名をScrapboxのリンク記法 [ページ名] に変換する。
    大文字小文字は無視して照合し、置き換えにはページ側の表記を使う（「scrapbox」と
    書いても [Scrapbox] ページに繋がるようにするため）。
    min_length未満の短いページ名は、無関係な文字列に当たって誤リンクを量産するので対象外。"""
    candidates = sorted(
        {p.strip() for p in pages if len(p.strip()) >= min_length},
        key=len,
        reverse=True,
    )
    if not candidates:
        return text
    candidates = [(title, _lower(title)) for title in candidates]

    out = []
    pos = 0
    for m in _PROTECTED_RE.finditer(text):
        out.append(_link_segment(text[pos:m.start()], candidates))
        out.append(m.group())
        pos = m.end()
    out.append(_link_segment(text[pos:], candidates))
    return ''.join(out)


def _normalize(s):
    return s.strip().lower()


def _bigrams(s):
    s = _normalize(s)
    if len(s) <= 1:
        return {s}
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _dice_coefficient(a, b):
    bigrams_a = _bigrams(a)
    bigrams_b = _bigrams(b)
    if not bigrams_a or not bigrams_b:
        return 0.0
    overlap = len(bigrams_a & bigrams_b)
    return 2 * overlap / (len(bigrams_a) + len(bigrams_b))
