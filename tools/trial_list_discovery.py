"""Run a bounded, resumable football list trial; never import questions."""
import argparse
from copy import deepcopy
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path

from daily_challenge import normalize, play_label
from tools.challenge_difficulty import LEVELS, count_based_reason, validate_assessment
from tools.maintain_challenge_bank import configured_writer, markdown_text, queue_lock
from tools.maintain_list_research import maintain, source_allowed
from tools.discover_football_lists import digest, validate_question

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIRECTORY = ROOT / 'data' / 'challenge-football-list-trial'


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(temp, path)


def read_research(path):
    if not path.exists():
        return {'candidates': []}
    data = json.loads(path.read_text(encoding='utf-8'))
    if data.get('kind') != 'football-list-research' or not isinstance(data.get('candidates'), list):
        raise ValueError('The trial research queue is invalid.')
    return data


def preliminary(data):
    """Return unique AI-critic-passing candidates; none is certified factually correct."""
    results = []
    seen_pools = set()
    seen_prompts = set()
    for candidate in data['candidates']:
        try:
            critique = candidate['critique']
            assessment = validate_assessment(candidate['difficultyAssessment'])
            question = candidate['question']
            answers = question['answers']
            group = candidate['group']
            raw = {'listIndex': 0, 'prompt': question['prompt'], 'scopeNote': question.get('scopeNote', ''),
                   'answers': [{'itemIndex': i, 'name': answer['name']} for i, answer in enumerate(answers)]}
            source_allowed(candidate['source'])
            if (candidate['digest'] != digest(candidate) or candidate['status'] != 'needs-human-verification'
                    or not isinstance(critique, dict) or critique.get('passed') is not True
                    or not isinstance(critique.get('reason'), str) or play_label(assessment['level']) not in LEVELS
                    or count_based_reason(assessment['reason'])
                    or validate_question(raw, [group], candidate['sourceDate']) != question):
                continue
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        pool = tuple(sorted(normalize(answer['name']) for answer in answers))
        prompt = normalize(question.get('prompt', ''))
        if not prompt or not pool or pool in seen_pools or prompt in seen_prompts:
            continue
        seen_pools.add(pool)
        seen_prompts.add(prompt)
        results.append(candidate)
    return results


def counts_for(candidates):
    counts = Counter(play_label(candidate['difficultyAssessment']['level']) for candidate in candidates)
    return {level: counts[level] for level in LEVELS}


def target_for(counts, attempts, target):
    eligible = [level for level in LEVELS if counts[level] < target]
    if not eligible:
        return None
    return min(eligible, key=lambda level: (counts[level], (LEVELS.index(level) - attempts) % len(LEVELS)))


def write_report(path, candidates, manifest, target):
    lines = ['# Football list trial — preliminary review', '',
             '**No questions have been imported.** These candidates passed an AI critique only. '
             'A person must check each source, the scope, every answer and completeness; '
             'a difficulty is an independent model suggestion, not a verified fact.', '',
             f"**Stop reason:** {markdown_text(manifest['stopReason'])}  ",
             f"**Attempted source passes:** {manifest['attemptsTotal']}  ",
             '**Target:** ' + str(target) + ' per difficulty', '']
    for level in LEVELS:
        selected = [candidate for candidate in candidates if play_label(candidate['difficultyAssessment']['level']) == level]
        lines.extend([f'## {level} ({len(selected)}/{target})', ''])
        if not selected:
            lines.extend(['No preliminary candidates at this difficulty yet.', ''])
        for candidate in selected:
            question = candidate['question']
            lines.extend(['### ' + markdown_text(question['prompt']), '',
                          *([markdown_text(question['scopeNote']), ''] if question.get('scopeNote') else []),
                          '**Status:** Requires human fact and completeness review  ',
                          '**Candidate digest:** `' + candidate['digest'] + '`  ',
                          '**Source:** <' + candidate['source'] + '>  ',
                          '**Source date:** ' + markdown_text(candidate['sourceDate']) + '  ',
                          '**Difficulty suggestion:** ' + markdown_text(candidate['difficultyAssessment']['reason']) + '  ',
                          '**AI critique:** ' + markdown_text(candidate['critique']['reason']), '',
                          '**Answers and source items:**', ''])
            for answer, evidence in zip(question['answers'], candidate['group']['items']):
                lines.append('- ' + markdown_text(answer['name']) + ' — ' + markdown_text(evidence))
            lines.append('')
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text('\n'.join(lines), encoding='utf-8')
    os.replace(temp, path)


def run(directory, writer, *, max_attempts=40, per_level=5, maintain_fn=maintain,
        on_progress=lambda manifest, data: None):
    """Attempt new source passes, preserving candidates and incomplete AI checkpoints."""
    if type(max_attempts) is not int or not 1 <= max_attempts <= 100:
        raise ValueError('Trial attempts must be between 1 and 100.')
    if type(per_level) is not int or not 1 <= per_level <= 20:
        raise ValueError('Trial target must be between 1 and 20 per level.')
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    manifest_path = directory / 'trial-summary.json'
    with queue_lock(manifest_path):
        return _run(directory, writer, max_attempts=max_attempts, per_level=per_level, maintain_fn=maintain_fn,
                    on_progress=on_progress)


def _run(directory, writer, *, max_attempts, per_level, maintain_fn, on_progress):
    queue_path = directory / 'research.json'
    manifest_path = directory / 'trial-summary.json'
    report_path = directory / 'trial-review.md'
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        if manifest.get('kind') != 'football-list-trial' or manifest.get('targetPerLevel') != per_level:
            raise ValueError('The existing trial has a different target or format.')
        if type(manifest.get('attemptsTotal')) is not int or manifest['attemptsTotal'] < 0:
            raise ValueError('The existing trial attempt count is invalid.')
    else:
        manifest = {'kind': 'football-list-trial', 'version': 1, 'targetPerLevel': per_level,
                    'attemptsTotal': 0, 'startedAt': datetime.now(timezone.utc).isoformat()}
    source_errors = 0
    stop = 'attempt-limit'
    for _ in range(max_attempts):
        data = read_research(queue_path)
        eligible = preliminary(data)
        target = target_for(counts_for(eligible), manifest['attemptsTotal'], per_level)
        if target is None:
            stop = 'preliminary-targets-met'
            break
        unresolved = [candidate for candidate in data['candidates']
                      if candidate.get('digest') not in data.get('decisions', {})
                      and (candidate.get('critique') or {}).get('passed') is not False]
        if len(unresolved) >= 100 and not data.get('pending') and not data.get('inFlightSource'):
            stop = 'research-queue-full'
            break
        issue = maintain_fn(queue_path, writer, max_pending=100, target_level=target)
        manifest['attemptsTotal'] += 1
        manifest['lastIssue'] = issue
        data = read_research(queue_path)
        eligible = preliminary(data)
        manifest.update({'counts': counts_for(eligible), 'pendingModelStage': bool(data.get('pending')),
                         'sourceAwaitingRetry': bool(data.get('inFlightSource')),
                         'updatedAt': datetime.now(timezone.utc).isoformat(), 'stopReason': 'in-progress'})
        save_json(manifest_path, manifest)
        write_report(report_path, eligible, manifest, per_level)
        on_progress(deepcopy(manifest), deepcopy(data))
        if issue and issue.get('kind') == 'service':
            stop = 'provider-unavailable'
            break
        if issue and issue.get('kind') == 'source':
            source_errors += 1
            if data.get('pending') or source_errors >= 3:
                stop = 'source-unavailable'
                break
        else:
            source_errors = 0
    data = read_research(queue_path)
    eligible = preliminary(data)
    if target_for(counts_for(eligible), manifest['attemptsTotal'], per_level) is None:
        stop = 'preliminary-targets-met'
    manifest.update({'counts': counts_for(eligible), 'pendingModelStage': bool(data.get('pending')),
                     'sourceAwaitingRetry': bool(data.get('inFlightSource')),
                     'updatedAt': datetime.now(timezone.utc).isoformat(), 'stopReason': stop,
                     'imported': False, 'needsHumanVerification': True})
    save_json(manifest_path, manifest)
    write_report(report_path, eligible, manifest, per_level)
    on_progress(deepcopy(manifest), deepcopy(data))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, default=DEFAULT_DIRECTORY)
    parser.add_argument('--max-attempts', type=int, default=40)
    parser.add_argument('--per-level', type=int, default=5)
    parser.add_argument('--provider', choices=('gemini', 'openai'), default='gemini')
    parser.add_argument('--model')
    parser.add_argument('--critic-model')
    args = parser.parse_args()
    result = run(args.directory, configured_writer(args.provider, args.model, args.critic_model),
                 max_attempts=args.max_attempts, per_level=args.per_level)
    print(json.dumps(result, ensure_ascii=False))
    print('Review report:', args.directory / 'trial-review.md')
    print('AI critique is preliminary; no questions were imported.')


if __name__ == '__main__':
    main()
