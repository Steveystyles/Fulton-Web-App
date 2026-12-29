"""Find possible independent evidence for list questions; do not certify answers."""
import argparse
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

import quiz_evidence
from daily_challenge import valid_source
from tools.discover_football_lists import digest as candidate_digest
from tools.discovery_evidence import contains_player_name
from tools.maintain_challenge_bank import markdown_text, queue_lock


def source_family(url):
    try:
        host = (urlsplit(url).hostname or '').lower().rstrip('.')
    except ValueError:
        return ''
    if host in {'www.bbc.co.uk', 'www.bbc.com', 'news.bbc.co.uk'}:
        return 'bbc'
    if host in {'inside.fifa.com', 'www.fifa.com'}:
        return 'fifa'
    return host.removeprefix('www.')


def evidence_query(question, names):
    text = re.sub(r'\bas of\s+\d{1,2}\s+[A-Za-z]+\s+\d{4}\b', '', question, flags=re.I)
    text = re.sub(r'^name as many players as you can who\s+', '', text, flags=re.I)
    return ' '.join(('football ' + text + ' ' + ' '.join(names[:3])).split())[:300]


def select_evidence(candidate, results):
    """Keep short matching excerpts, without asserting source independence or completeness."""
    names = [answer['name'] for answer in candidate['question']['answers']]
    primary = source_family(candidate['source'])
    generic = {'name', 'many', 'players', 'player', 'different', 'separate', 'january', 'february',
               'march', 'april', 'may', 'june', 'july', 'august', 'september', 'october', 'november', 'december'}
    words = quiz_evidence.substantive_words(candidate['question']['prompt'], answer=' '.join(names), limit=25)
    def stem(word):
        word = quiz_evidence.token_stem(word)
        return word[:-1] if word.endswith('s') and len(word) > 3 else word
    anchors = {stem(word) for word in words if word not in generic and not word.isdigit()}
    minimum_terms = min(2, len(anchors))
    chosen = []
    seen = set()
    for result in results[:50]:
        if not isinstance(result, dict):
            continue
        url, excerpt = result.get('source_url'), result.get('excerpt')
        try:
            parsed = urlsplit(url)
            family = source_family(url)
        except (TypeError, ValueError):
            continue
        if (not isinstance(url, str) or len(url) > 1200 or any(ord(ch) < 32 or ch in '<>\\' for ch in url)
                or parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
                or not family or family == primary or family in seen or not isinstance(excerpt, str)
                or primary in url.casefold()):
            continue
        words = excerpt.split()[:1000]
        if not words:
            continue
        # Prefer windows that contain both answer names and words from the claim.
        windows = [' '.join(words[i:i + 25]) for i in range(max(1, len(words) - 24))]
        def score(text):
            matches = sum(contains_player_name(text, name) for name in names)
            terms = {stem(word) for word in quiz_evidence.normalized_tokens(text)} & anchors
            return (matches + 2 * min(len(terms), 3), matches, len(terms)) if matches and len(terms) >= minimum_terms and minimum_terms else (0, 0, 0)
        window = max(windows, key=score)
        matches = [name for name in names if contains_player_name(window, name)]
        terms = sorted({stem(word) for word in quiz_evidence.normalized_tokens(window)} & anchors)
        if not matches or not minimum_terms or len(terms) < minimum_terms:
            continue
        seen.add(family)
        chosen.append({'url': url, 'title': str(result.get('title') or family)[:220],
                       'excerpt': window, 'mentionedAnswers': matches, 'matchingTerms': terms,
                       'note': 'A name mention alone does not establish the claim or a complete answer pool.'})
        if len(chosen) >= 5:
            break
    return chosen


def research(candidate, *, collect=quiz_evidence.collect_wikipedia_question_evidence):
    if not isinstance(candidate, dict) or candidate.get('digest') != candidate_digest(candidate):
        raise ValueError('The research candidate changed.')
    if not valid_source(candidate.get('source')) or not source_family(candidate['source']):
        raise ValueError('The research source is invalid.')
    question = candidate.get('question') or {}
    answers = question.get('answers')
    if (not isinstance(question.get('prompt'), str) or not isinstance(answers, list)
            or not 2 <= len(answers) <= 20 or any(not isinstance(a, dict) or not isinstance(a.get('name'), str) for a in answers)):
        raise ValueError('The research candidate has invalid answers.')
    names = [answer['name'] for answer in answers]
    scoped_prompt = question['prompt'] + ' ' + question.get('scopeNote', '')
    probe = {'question': scoped_prompt, 'correct_answer': names[0],
             'evidence_query': evidence_query(scoped_prompt, names)}
    try:
        results = collect(probe, timeout_sec=8, max_results=6, max_pages=3)
    except (quiz_evidence.EvidenceSearchUnavailable, OSError, ValueError, RuntimeError):
        return {'candidateDigest': candidate['digest'], 'status': 'search-unavailable', 'sources': [],
                'note': 'No corroboration was established; retry the public search later.'}
    sources = select_evidence(candidate, results if isinstance(results, list) else [])
    return {'candidateDigest': candidate['digest'], 'status': 'sources-to-review' if sources else 'no-matching-excerpts',
            'sources': sources,
            'note': 'Search results are leads, not proof of the claim, source independence, or list completeness.'}


def write_report(path, candidate, evidence):
    question = candidate['question']
    lines = ['# Independent-source leads', '', '**Question:** ' + markdown_text(question['prompt']), '',
             *([markdown_text(question['scopeNote']), ''] if question.get('scopeNote') else []),
             '**Status:** ' + markdown_text(evidence['status']), '', markdown_text(evidence['note']), '']
    for source in evidence['sources']:
        lines.extend(['## ' + markdown_text(source['title']), '', '<' + source['url'] + '>', '',
                      '**Names mentioned in this excerpt:** ' + ', '.join(markdown_text(n) for n in source['mentionedAnswers']), '',
                      '> ' + markdown_text(source['excerpt']), ''])
    path.write_text('\n'.join(lines), encoding='utf-8')


def enrich_one(queue_path, *, collect=quiz_evidence.collect_wikipedia_question_evidence):
    """Attach search leads to one research candidate without changing its digest or status."""
    from tools.maintain_list_research import report, save, DEFAULT_REPORT
    if not queue_path.exists():
        return None
    with queue_lock(queue_path):
        data = json.loads(queue_path.read_text(encoding='utf-8'))
        if data.get('kind') != 'football-list-research' or not isinstance(data.get('candidates'), list):
            raise ValueError('Invalid research queue.')
        leads = data.setdefault('evidenceLeads', {})
        if not isinstance(leads, dict):
            raise ValueError('Invalid independent-evidence records.')
        decisions = data.get('decisions') or {}
        candidates = [item for item in data['candidates'] if item.get('digest') not in decisions]
        # Unsearched records get priority, then temporarily unavailable searches may be retried.
        candidate = next((item for item in candidates if item.get('digest') not in leads), None)
        if candidate is None:
            candidate = next((item for item in candidates
                              if leads.get(item.get('digest'), {}).get('status') == 'search-unavailable'), None)
        if candidate is None:
            return None
        evidence = research(candidate, collect=collect)
        leads[candidate['digest']] = evidence
        save(queue_path, data)
        report(queue_path.with_name(DEFAULT_REPORT.name), data)
        return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--queue', type=Path, required=True)
    parser.add_argument('--candidate-digest', required=True)
    parser.add_argument('--output', type=Path, required=True, help='New JSON result file')
    args = parser.parse_args()
    report = args.output.with_suffix('.md')
    if args.output.resolve() in {args.queue.resolve(), report.resolve()} or report.resolve() == args.queue.resolve():
        parser.error('Output and report must be distinct from each other and the research queue.')
    with queue_lock(args.queue):
        data = json.loads(args.queue.read_text(encoding='utf-8'))
        matches = [item for item in data.get('candidates', []) if item.get('digest') == args.candidate_digest]
        if data.get('kind') != 'football-list-research' or len(matches) != 1:
            raise ValueError('Candidate missing or ambiguous.')
        candidate = matches[0]
    evidence = research(candidate)
    with queue_lock(args.output):
        args.output.parent.mkdir(parents=True, exist_ok=True)
        if args.output.exists() or report.exists():
            raise ValueError('Choose a new output and report filename.')
        with args.output.open('x', encoding='utf-8', newline='\n') as handle:
            json.dump(evidence, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
        write_report(report, candidate, evidence)
    print(json.dumps({'status': evidence['status'], 'sources': len(evidence['sources']), 'imported': False}))


if __name__ == '__main__':
    main()
