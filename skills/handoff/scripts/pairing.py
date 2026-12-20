"""Budgeted extractive pairing for already selected, redacted messages."""
import re
from functools import lru_cache
from itertools import product


RISK = re.compile(
    r'未(?:完成|执行|验证|提交|发布|部署|解决|修复|测试|通过|确认)|失败|报错|回滚|撤销|'
    r'不允许|禁止|尚未|没有|仍需|待(?:确认|处理|验证|补充)|无法|暂不|不能|仅在|'
    r'未上线|未合并|尚需|不可|切勿|不要|\b(?:not|never|failed|pending|unverified|blocked)\b', re.I)
DONE = re.compile(r'完成|通过|成功|已(?:处理|更新|验证|提交|发布|修复|部署|执行|确认|解决|修改)'
                  r'|\b(?:passed|completed|deployed|fixed)\b', re.I)
STATUS = re.compile(r'未完成|未执行|未验证|未提交|未发布|失败|通过|成功|完成|待验证|回滚|'
                    r'已提交|已发布|禁止|不要|不允许|不能|没有|尚未|取消|撤销|未部署|仅|只读|已修复|未修复')
FENCE = re.compile(r'^\s*(~{3,}|\x60{3,})')


def answer_groups(messages):
    """Each answer consumes the preceding user messages in its own turn."""
    groups = {}
    pending = []
    turn = None
    for m in messages:
        if m.t != turn:
            pending = []
            turn = m.t
        if m.role == 'U':
            pending.append(m.seq)
        else:
            if pending:
                groups[m.seq] = pending
            pending = []
    return groups


def paragraphs(text):
    """Exclude fenced code, including unfinished blocks."""
    fence = None
    buf = []
    for line in text.splitlines():
        if fence:
            marker = line.strip()
            if marker.startswith(fence) and not marker.strip(fence[0]):
                fence = None
            continue
        match = FENCE.match(line)
        if match:
            fence = match[1]
        if match or not line.strip():
            if buf:
                yield '\n'.join(buf).strip()
                buf = []
        else:
            buf.append(line)
    if buf:
        yield '\n'.join(buf).strip()


def excerpt(text, limit, count):
    if count(text) <= limit:
        return text
    parts = list(paragraphs(text))
    required = set()
    choices = []
    for i, part in enumerate(parts):
        risk = bool(RISK.search(part))
        if risk:
            required.add(i)
        if part.startswith(('#', '|', '>')):
            if risk:
                return None
            continue
        if not 7 <= count(part) <= limit:
            continue
        score = 5*risk + 3*bool(DONE.search(part)) + bool(STATUS.search(part))
        if score:
            score += (i == 0) + (i == len(parts)-1)
            if score >= 2:
                choices.append((score, i))
    if not choices:
        return None
    required.add(max(choices)[1])
    body = '\n[…]\n'.join(parts[i] for i in sorted(required))
    # A warning hidden inside a skipped block also vetoes the excerpt.
    if count(body) > limit or RISK.findall(body) != RISK.findall(text):
        return None
    return '[节选] ' + body


def improve(messages, original, line, header, budget, count, hits):
    """Try four excerpt sizes, preserving the baseline if none improves pairing."""
    index = {m.seq: m for m in messages}
    users = {j for j in original if index[j].role == 'U'}
    answers = original.keys() - users
    if not users:
        return original
    groups = {a: us for a, us in answer_groups(messages).items() if users.intersection(us)}
    first = min(users)
    targets = sorted(groups, key=lambda a: (first not in groups[a], -a))
    protected = set(sorted(answers)[-3:]) | {min(original)}

    def quality(rows):
        paired = [a for a, us in groups.items() if a in rows
                  and all(rows.get(j) == index[j].text for j in us)]
        full = sum(rows[a] == index[a].text for a in paired)
        cuts = sum(rows[a] != original[a] for a in answers)
        return len(paired), full, -cuts

    base = best_score = quality(original)
    if base[0] == len(groups):
        return original

    def total(rows):
        return count(header + ''.join(line(index[j], rows[j]) for j in sorted(rows)))

    @lru_cache(None)
    def cost(j, text):
        return count(line(index[j], text))

    cached_count = lru_cache(4096)(count)
    available = budget - total(original)
    best = original
    # Under tight budgets long replies can crowd out several full pairs.
    # Compare recency-first with shortest-first, retaining recency on ties.
    shortest = sorted(targets, key=lambda a: cached_count(index[a].text))

    @lru_cache(None)
    def candidate(a, cap):
        return excerpt(index[a].text, cap, cached_count)

    for order, cap in product((targets, shortest), (48, 80, 120, 160)):
        rows = original.copy()
        left = available
        for a in answers - protected:
            # Keep direct topic hits and previously truncated answers intact.
            if index[a].t in hits or rows[a] != index[a].text:
                continue
            part = candidate(a, cap)
            if part and cost(a, part) < cost(a, rows[a]):
                left += cost(a, rows[a]) - cost(a, part)
                rows[a] = part

        for a in order:
            # Add a response and any missing follow-ups together, or skip both.
            pack = {j: index[j].text for j in groups[a] if rows.get(j) != index[j].text}
            if a not in rows:
                text = index[a].text
                part = candidate(a, cap)
                if not part or (index[a].t in hits and part != text):
                    continue
                pack[a] = part
            delta = sum(cost(j, text) - (cost(j, rows[j]) if j in rows else 0)
                        for j, text in pack.items())
            if delta <= left:
                rows.update(pack)
                left -= delta

        for a in sorted(answers, reverse=True):
            if rows[a] != original[a]:
                delta = cost(a, original[a]) - cost(a, rows[a])
                if delta <= left:
                    rows[a] = original[a]
                    left -= delta

        score = quality(rows)
        if (score[0] > base[0] and score[1] >= base[1] and score > best_score
                and total(rows) <= budget):
            best, best_score = rows, score
    return best


def rebalance(messages, baseline, line, header, budget, count, hits, priority, retained=()):
    """Try full user coverage, or fill gaps without evicting prior selections."""
    index = {m.seq: m for m in messages}
    users = [m.seq for m in messages if m.role == 'U']
    missing = [j for j in users if j not in baseline]
    if not missing:
        return baseline

    groups = answer_groups(messages)
    answers = [m.seq for m in messages if m.role == 'A']
    selected = baseline.keys() & set(answers)
    pending = {j for a in selected for j in groups.get(a, ())}
    costs = {j: count(line(index[j], index[j].text)) for j in missing}

    def total(rows):
        return count(header + ''.join(line(index[j], rows[j]) for j in sorted(rows)))

    # Keep a unit for source separators when multiple sessions share a budget.
    free = budget - total(baseline) - 1
    filled = baseline.copy()

    def rank(j):
        return (j not in pending, index[j].text not in retained, costs[j], -j)

    for j in sorted(missing, key=rank):
        if costs[j] <= free:
            filled[j] = index[j].text
            free -= costs[j]
    if filled != baseline and total(filled) > budget:
        filled = baseline
    if hits or all(j in filled for j in users):
        return filled

    # Don't rebuild huge histories or replace a shortened user instruction.
    if sum(costs.values()) > budget or any(
            j in baseline and baseline[j] != index[j].text for j in users):
        return filled
    recent = set(sorted(selected)[-10:])
    protected = {j for j in selected if j not in groups or j in recent or baseline[j] != index[j].text
                 or RISK.search(baseline[j]) or STATUS.search(baseline[j])
                 or DONE.search(baseline[j]) or priority.search(baseline[j])}
    fixed = {j: index[j].text for j in users}
    fixed.update((j, baseline[j]) for j in protected)
    left = budget - total(fixed) - 1
    if left < 0 or len(protected) == len(selected):
        return filled

    available = [j for j in reversed(answers) if j in groups and j not in protected]
    for j in available:
        costs[j] = count(line(index[j], index[j].text))

    def quality(rows):
        full = {j for j, text in rows.items() if text == index[j].text}
        pairs = [a for a, us in groups.items() if a in rows and full.issuperset(us)]
        complete = full.intersection(answers)
        return (len(complete), len(pairs), len(complete.intersection(pairs)),
                sum(costs[j] for j in complete if j not in protected and j in costs))

    best = filled
    minimum = quality(filled)
    for order in (available, sorted(available, key=costs.get)):
        rows = fixed.copy()
        remaining = left
        for j in order:
            if costs[j] <= remaining:
                rows[j] = index[j].text
                remaining -= costs[j]
        score = quality(rows)
        if (all(x >= y for x, y in zip(score[:3], minimum[:3]))
                and 10 * score[3] >= 9 * minimum[3]
                and (best is filled or score > quality(best)) and total(rows) <= budget):
            best = rows
    return best
