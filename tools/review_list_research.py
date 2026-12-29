"""Prepare a personally checked list discovery for review, without importing it."""
import argparse
import json
from pathlib import Path

from daily_challenge import LEVELS, PLAY_LEVELS
from tools.challenge_difficulty import validate_assessment
from tools.discover_football_lists import digest as candidate_digest
from tools.draft_daily_challenge import digest, review_issue
from tools.football_facts import published_page
from tools.maintain_challenge_bank import queue_lock
from tools.review_list_evidence import checked_source, verify_question


def prepare(candidate, primary_page, corroboration, corroboration_page, *, level, fact_reason,
            difficulty_reason, aliases=None, revised_prompt=None, revised_scope_note=None, wording_reason=None):
    """Record a person's explicit checks. AI approval alone never calls this function."""
    if (type(level) is not int or level not in range(4) or not isinstance(fact_reason, str)
            or not 10 <= len(fact_reason.strip()) <= 1000 or not isinstance(difficulty_reason, str)
            or not 10 <= len(difficulty_reason.strip()) <= 500):
        raise ValueError('A reviewed level and separate substantive fact and difficulty notes are required.')
    if (not isinstance(candidate, dict) or not isinstance(candidate.get('critique'), dict)
            or candidate['critique'].get('passed') is not True):
        raise ValueError('The research candidate needs a passing preliminary AI critique.')
    assessment = validate_assessment(candidate.get('difficultyAssessment'))
    source = checked_source(candidate.get('source'))
    corroboration = checked_source(corroboration)
    try:
        intact = (candidate.get('digest') == candidate_digest(candidate)
                  and candidate.get('status') == 'needs-human-verification'
                  and isinstance(candidate.get('question'), dict)
                  and candidate['question'].get('category') == 'football'
                  and isinstance(candidate['question'].get('answers'), list)
                  and all(isinstance(answer, dict) and answer.get('aliases') == []
                          for answer in candidate['question']['answers']))
    except (KeyError, TypeError, ValueError):
        intact = False
    if not intact:
        raise ValueError('The research candidate changed or has invalid answer data.')
    proposal = candidate['question']
    original_note = proposal.get('scopeNote', '')
    if not isinstance(original_note, str):
        raise ValueError('The original scope note is invalid.')
    prompt = proposal['prompt'] if revised_prompt is None else revised_prompt.strip() if isinstance(revised_prompt, str) else ''
    note = original_note if revised_scope_note is None else revised_scope_note.strip() if isinstance(revised_scope_note, str) else None
    if not prompt or note is None:
        raise ValueError('The reviewed wording or scope note is invalid.')
    changed = prompt != proposal['prompt'] or note != original_note
    if changed:
        if not isinstance(wording_reason, str) or not 10 <= len(wording_reason.strip()) <= 500:
            raise ValueError('Changed wording or scope needs a separate substantive wording review.')
    elif wording_reason is not None:
        raise ValueError('A wording reason requires a changed question or scope note.')
    aliases = {} if aliases is None else aliases
    if not isinstance(aliases, dict) or any(name not in {a['name'] for a in proposal['answers']} for name in aliases):
        raise ValueError('Surname reviews must refer to proposed players.')
    answers = []
    reviews = {}
    for answer in proposal['answers']:
        name = answer['name']
        review = aliases.get(name)
        if review is not None:
            if (not isinstance(review, dict) or set(review) != {'surname', 'reason'}
                    or not isinstance(review['surname'], str) or not isinstance(review['reason'], str)
                    or not 10 <= len(review['reason'].strip()) <= 500):
                raise ValueError('Every surname needs a separate ambiguity review.')
            surname = review['surname'].strip()
            reviews[name] = {'surname': surname, 'reason': review['reason'].strip()}
            accepted = [surname]
        else:
            accepted = []
        answers.append({'name': name, 'aliases': accepted})
    question = {'id': 'ai-list-' + candidate['digest'][:24], 'level': level, 'category': 'football',
                'topic': 'football-list-discovery', 'prompt': prompt, 'mode': 'pool',
                'required': len(answers), 'answers': answers, 'source': source,
                'sourceDate': candidate['sourceDate'], 'sourceList': candidate['group'],
                'corroborationSource': corroboration, 'researchDigest': candidate['digest']}
    if note:
        question['scopeNote'] = note
    check = verify_question(question, primary_page, corroboration_page)
    evidence = [{'answer': answer['name'], 'sources': [
        {'source_url': source, 'title': candidate['group']['heading'], 'snippet': 'Reviewed source list item',
         'excerpt': row},
        {'source_url': corroboration, 'title': 'Independent source', 'snippet': 'Player name checked in page text',
         'excerpt': answer['name']}]} for answer, row in zip(answers, candidate['group']['items'])]
    draft = {'question': question, 'evidence': evidence, 'critique': candidate['critique'],
             'difficultyAssessment': assessment,
             'difficultyDecision': {'level': level, 'previousLevel': LEVELS.index(assessment['level']),
                                    'reason': difficulty_reason.strip(), 'originalDigest': candidate['digest']},
             'discoveryReview': {'verified': True, 'reason': fact_reason.strip(),
                                 'candidateDigest': candidate['digest'], 'originalPrompt': proposal['prompt'],
                                 'originalScopeNote': original_note,
                                 'independentSource': corroboration,
                                 'aliasReviews': reviews}, 'factCheck': check}
    if changed:
        draft['wordingRevision'] = {'originalPrompt': proposal['prompt'], 'originalScopeNote': original_note,
                                    'reason': wording_reason.strip(),
                                    'originalDigest': candidate['digest']}
    draft['digest'] = digest(draft)
    issue = review_issue(draft)
    if issue:
        raise ValueError(issue)
    return draft


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--queue', type=Path, required=True, help='List research queue')
    parser.add_argument('--candidate-digest', required=True, help='Full candidate digest from the research report')
    parser.add_argument('--output', type=Path, required=True, help='New review draft file')
    parser.add_argument('--corroboration', required=True, help='Independent allowed publisher URL mentioning every player')
    parser.add_argument('--level', choices=[level.lower() for level in PLAY_LEVELS], required=True)
    parser.add_argument('--fact-reason', required=True, help='How completeness, scope and facts were verified')
    parser.add_argument('--difficulty-reason', required=True, help='Why the chosen difficulty fits')
    parser.add_argument('--aliases', type=Path, help='Optional JSON mapping player names to surname and review reason')
    parser.add_argument('--prompt-file', type=Path, help='Optional reviewer-edited prompt in a UTF-8 text file')
    parser.add_argument('--scope-note-file', type=Path, help='Optional reviewer-edited visible scope note')
    parser.add_argument('--wording-reason', help='Why the reviewed wording or scope was changed')
    args = parser.parse_args()
    if args.queue.resolve() == args.output.resolve():
        parser.error('The output must not overwrite the research queue.')
    with queue_lock(args.queue):
        document = json.loads(args.queue.read_text(encoding='utf-8'))
        matches = [c for c in document.get('candidates', []) if c.get('digest') == args.candidate_digest]
        if document.get('kind') != 'football-list-research' or len(matches) != 1:
            raise ValueError('The research candidate is missing or ambiguous.')
        candidate = matches[0]
    aliases = json.loads(args.aliases.read_text(encoding='utf-8')) if args.aliases else None
    source = checked_source(candidate.get('source'))
    secondary = checked_source(args.corroboration)
    primary_page = published_page(source)
    secondary_page = published_page(secondary)
    draft = prepare(candidate, primary_page, secondary, secondary_page,
                    level=[level.lower() for level in LEVELS].index(args.level),
                    fact_reason=args.fact_reason, difficulty_reason=args.difficulty_reason, aliases=aliases,
                    revised_prompt=args.prompt_file.read_text(encoding='utf-8').strip() if args.prompt_file else None,
                    revised_scope_note=args.scope_note_file.read_text(encoding='utf-8').strip() if args.scope_note_file else None,
                    wording_reason=args.wording_reason)
    with queue_lock(args.output):
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open('x', encoding='utf-8', newline='\n') as handle:
            json.dump({'version': 1, 'drafts': [draft]}, handle, ensure_ascii=False, indent=2)
            handle.write('\n')
    print('Prepared a reviewed draft; no question was imported.')


if __name__ == '__main__':
    main()
