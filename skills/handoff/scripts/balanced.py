"""Rule-only, no-query handoff. Source order and repeated user turns are significant."""
from collections import Counter
from pairing import answer_groups
import json
import re

CHANGE = re.compile(r'改成|改为|撤回|撤销|更正|纠正|作废|取消|不对|不用了|理解错|最终|instead|supersed|revert',re.I)
LIMIT = re.compile(r'不得|必须|不准|不允许|只读|不再|禁止|不要|绝不|仅限|不能|权限|限制|上限|阈值|never|must|do not',re.I)
STATE = re.compile(r'失败|通过|已验证|回滚|实测|验收|完成|未执行|未发布|未验证|尚未|已部署|未上线|待确认|blocked|failed|passed|pending|verified',re.I)
ID = re.compile(r'[A-Za-z]+[-/][\w./-]+|[0-9a-f]{7,40}\b|[a-zA-Z_]+\.[a-zA-Z_]+')
FENCE = re.compile(r'(?m)^[ \t]*(?:~{3,}|\x60{3,})')


def extract(messages, budget, count, prefix=''):
    """Use only selected, redacted messages. An empty result requests V1.4 fallback."""
    header = prefix + '[部分内容已裁剪] U 用户，A 助手。分数表示段号/总段数，按原序阅读。缺段可能包含撤销或验证条件。重复发言分别计数，缺失时不可推断总数。\n'
    space = budget - count(header) - 4
    if space < 128:
        return ''
    users = [m for m in messages if m.role == 'U']
    answers = [m for m in messages if m.role == 'A']
    if not users or not answers:
        return ''
    freq = Counter(m.text for m in users)
    turns = Counter(m.t for m in users)
    rows = {}

    def line(m, text, k=1, n=1):
        label = f' {k}/{n}' if n > 1 else ''
        return f'[T{m.t} {m.role}{label}] ' + json.dumps(text, ensure_ascii=False) + '\n'

    def add(m, text, k=1, n=1, cap=None):
        nonlocal space
        row = line(m, text, k, n)
        cost = count(row)
        if cost > space or (cap is not None and cost > cap):
            return False
        rows[m.seq, k] = row
        space -= cost
        return True

    for m in reversed(answers[-3:]):
        if not add(m, m.text):
            return ''

    # Reserve user messages before allocating space to older evidence.
    total = sum(count(line(m, m.text)) for m in users)
    crowded = total > space * .35
    user_limit = min(space * .46, budget * .36) if crowded else total
    recent_turns = {a.t for a in answers[-3:]}
    floor = space - user_limit

    def user_rank(m):
        if m is users[-1] or m is users[0] or m.t in recent_turns:
            return 6, m.seq
        if CHANGE.search(m.text):
            return 5, m.seq
        if freq[m.text] > 1:
            return 4, m.seq
        if LIMIT.search(m.text):
            return 3, m.seq
        return (2 if turns[m.t] > 1 else 1), m.seq

    for m in sorted(users, key=user_rank, reverse=True):
        if crowded and user_rank(m)[0] < 3:
            continue
        if not add(m, m.text, cap=space - floor) and (m is users[-1] or m is users[0]):
            return ''
    if any((m.seq, 1) not in rows for m in users if m.t in recent_turns):
        return ''

    # Under heavy pressure group replies with all preceding same-turn inputs.
    # Bound the space used by whole pairs so older evidence still competes.
    if total > budget * .20:
        by_answer = answer_groups(messages)
        by_seq = {m.seq: m for m in users}
        packs = []
        for a in answers[:-3]:
            request = [by_seq[j] for j in by_answer.get(a.seq, ()) if (j, 1) not in rows]
            cost = sum(count(line(m, m.text)) for m in request + [a])
            weight = (1.5 if a.seq >= answers[-12:][0].seq else 1)
            if STATE.search(a.text) or CHANGE.search(a.text):
                weight *= 1.25
            packs.append((cost / weight, -a.seq, cost, request + [a]))
        reserve = space * .14
        for _, _, cost, pack in sorted(packs):
            if cost <= space - reserve:
                for m in pack:
                    if (m.seq, 1) not in rows:
                        add(m, m.text)
        if crowded:
            for m in sorted(users, key=user_rank, reverse=True):
                if (m.seq, 1) not in rows:
                    add(m, m.text, cap=space - reserve * .55)

    # Digits may represent material revisions. Only rank similar layouts lower.
    parts = []
    patterns = Counter()
    for m in answers:
        if (m.seq, 1) in rows:
            continue
        split = [m.text] if FENCE.search(m.text) else re.split(r'\n\s*\n',m.text)
        for k, text in enumerate(split, 1):
            if text.strip():
                sig = re.sub(r'\d+', '#', text)
                patterns[sig] += 1
                parts.append((m, text, k, len(split), sig))

    def rank(item):
        m, text, k, n, sig = item
        # Avoid a long repetitive block outranking concise decisions.
        size = len(text)
        priority = (4 if CHANGE.search(text) or LIMIT.search(text) else
                    3 if STATE.search(text) else 2 if ID.search(text) else 1)
        band = 0 if size > 460 or patterns[sig] > 2 else (2 if n == 1 and size <= 180 else 1)
        return band, priority, -patterns[sig], m.seq, -k

    for m, text, k, n, _ in sorted(parts, key=rank, reverse=True):
        add(m, text, k, n)
    body = header + ''.join(rows[key] for key in sorted(rows))
    return body if count(body) <= budget else ''
