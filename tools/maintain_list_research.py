"""Keep AI-discovered football lists in a separate, human-only research queue."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path

from daily_challenge import play_label
from tools.champions_final_scorers_pool import SOURCE as EXAMPLE_SOURCE
from tools.discover_football_lists import discover, source_lists
from tools.discovery_evidence import published_source_date
from tools.challenge_difficulty import LEVELS
from tools.football_facts import published_page
from tools.maintain_challenge_bank import markdown_text, queue_lock
from tools.search_football_sources import LIST_QUERIES, canonical_list_source, search_combined_lists

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_QUEUE = ROOT / 'data' / 'challenge-list-research.json'
DEFAULT_REPORT = ROOT / 'data' / 'challenge-list-research.md'


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(temp, path)


def report(path, data):
    lines = ['# Football list research', '',
             '**Research only:** AI review does not prove completeness or correctness. '
             'Check the source, its scope, every answer, aliases and independent evidence. '
             'These candidates cannot be imported from this queue.', '']
    for candidate in data['candidates']:
        decision = data.get('decisions', {}).get(candidate['digest'])
        question = candidate['question']
        critique = candidate.get('critique') or {}
        assessment = candidate.get('difficultyAssessment') or {}
        lines.extend(['## ' + markdown_text(question['prompt']), '',
                      *([markdown_text(question['scopeNote']), ''] if question.get('scopeNote') else []),
                      '**Status:** ' + markdown_text(decision['status'] if decision else 'Needs human verification') + '  ',
                      '**Candidate digest:** `' + candidate['digest'] + '`  ',
                      '**Source:** <' + candidate['source'] + '>  ',
                      '**Source date:** ' + markdown_text(candidate['sourceDate']) + '  ',
                      '**AI critique:** ' + ('Passed — ' if critique.get('passed') is True else 'Failed — ' if critique.get('passed') is False else '') + markdown_text(critique.get('reason', 'Awaiting review')) + '  ',
                      '**Suggested difficulty:** ' + markdown_text(assessment.get('level', 'Not assessed')) + '  ',
                      '**Requested difficulty:** ' + markdown_text(candidate.get('requestedLevel', 'Not specified')) + '  ',
                      '**Source list:** ' + markdown_text(candidate['group']['heading']), '',
                      '**Answers and supporting source items:**', ''])
        for answer, evidence in zip(question['answers'], candidate['group']['items']):
            lines.append('- ' + markdown_text(answer['name']) + ' — ' + markdown_text(evidence))
        lines.append('')
        leads = data.get('evidenceLeads', {}).get(candidate['digest'])
        if isinstance(leads, dict):
            lines.extend(['**Independent-source search:** ' + markdown_text(leads.get('status', 'unknown')), '',
                          markdown_text(leads.get('note', 'Search results require human checking.')), ''])
            for source in leads.get('sources', []):
                lines.extend(['- <' + source['url'] + '> — names in excerpt: '
                              + ', '.join(markdown_text(name) for name in source['mentionedAnswers']),
                              '  - ' + markdown_text(source['excerpt'])])
            lines.append('')
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text('\n'.join(lines), encoding='utf-8')
    os.replace(temp, path)


def source_allowed(source):
    if source == EXAMPLE_SOURCE:
        return source
    canonical = canonical_list_source(source)
    if canonical != source:
        raise ValueError('Research source must be canonical.')
    return source


def maintain(path, writer, *, fetch=published_page, search=search_combined_lists, max_pending=30, target_level=None):
    """Search and attempt one list, or resume a checkpoint; never touch the live bank."""
    if type(max_pending) is not int or not 1 <= max_pending <= 100:
        raise ValueError('Invalid research queue limit.')
    target_level = play_label(target_level)
    if target_level is not None and target_level not in LEVELS:
        raise ValueError('Unknown requested difficulty.')
    with queue_lock(path):
        if path.exists():
            data = json.loads(path.read_text(encoding='utf-8'))
            if (data.get('version') != 1 or data.get('kind') != 'football-list-research'
                    or not isinstance(data.get('candidates'), list) or not isinstance(data.get('attemptedSources'), list)
                    or type(data.get('searchAttempts')) is not int or data['searchAttempts'] < 0):
                raise ValueError('Invalid research queue.')
        else:
            data = {'version': 1, 'kind': 'football-list-research', 'candidates': [],
                    'attemptedSources': [], 'sourceBacklog': [], 'searchAttempts': 0, 'errors': []}
        if (not isinstance(data.setdefault('sourceBacklog', []), list)
                or not isinstance(data.setdefault('deferredSources', []), list)):
            raise ValueError('Invalid research source backlog.')
        decisions = data.setdefault('decisions', {})
        if not isinstance(decisions, dict):
            raise ValueError('Invalid research decisions.')
        outstanding = [candidate for candidate in data['candidates']
                       if candidate.get('digest') not in decisions
                       and (candidate.get('critique') or {}).get('passed') is not False]
        if len(outstanding) >= max_pending and not data.get('pending') and not data.get('inFlightSource'):
            return None
        pending = data.get('pending')
        page = None
        source = None
        issue = None

        def finish_source(item):
            if item not in data['attemptedSources']:
                data['attemptedSources'].append(item)
            data.pop('inFlightSource', None)
            data.pop('inFlightTarget', None)

        def defer_source(item):
            if item not in data['deferredSources']:
                data['deferredSources'].append(item)
            data.pop('inFlightSource', None)
            data.pop('inFlightTarget', None)

        if pending:
            source = source_allowed(pending.get('source'))
            if data.get('inFlightSource') not in (None, source):
                raise ValueError('The pending candidate and in-flight source differ.')
            data['inFlightSource'] = source  # Upgrade older saved checkpoints safely.
            data.setdefault('inFlightTarget', pending.get('requestedLevel'))
            save(path, data)
            try:
                page = fetch(source)
            except (ValueError, RuntimeError, OSError) as error:
                issue = {'kind': 'source', 'reason': f'List research source unavailable ({type(error).__name__}).'}
        else:
            if not data.get('inFlightSource') and not data['sourceBacklog']:
                count = data['searchAttempts']
                data['searchAttempts'] = count + 1
                try:
                    found = search(LIST_QUERIES[count % len(LIST_QUERIES)], offset=(count // len(LIST_QUERIES) % 101) * 4)
                except (ValueError, RuntimeError, OSError):
                    found = []
                # Retry unreachable sources after fresh search results, without retrying in the same pass.
                candidates = [*found[:5], EXAMPLE_SOURCE, *found[5:], *data['deferredSources']]
                data['deferredSources'] = []
                for item in candidates:
                    try:
                        item = source_allowed(item)
                    except ValueError:
                        continue
                    if item not in data['attemptedSources'] and item not in data['sourceBacklog']:
                        data['sourceBacklog'].append(item)
            checked = 0
            while (data.get('inFlightSource') or data['sourceBacklog']) and checked < 6:
                item = data.get('inFlightSource') or data['sourceBacklog'].pop(0)
                try:
                    item = source_allowed(item)
                except ValueError:
                    data.pop('inFlightSource', None)
                    data.pop('inFlightTarget', None)
                    continue
                if item in data['attemptedSources']:
                    data.pop('inFlightSource', None)
                    data.pop('inFlightTarget', None)
                    continue
                checked += 1
                if not data.get('inFlightSource'):
                    data['inFlightSource'] = item
                    data['inFlightTarget'] = target_level
                save(path, data)  # Source is durable before fetching or making an AI call.
                try:
                    candidate_page = fetch(item)
                    if source_lists(candidate_page) and published_source_date(candidate_page):
                        source, page = item, candidate_page
                        break
                    finish_source(item)
                except (ValueError, RuntimeError, OSError):
                    defer_source(item)
                save(path, data)
            if page is None:
                issue = {'kind': 'source', 'reason': 'No new reachable dated list source found in this pass.'}
        if page is not None:
            try:
                def checkpoint(candidate):
                    data['pending'] = deepcopy(candidate)
                    data['updatedAt'] = datetime.now(timezone.utc).isoformat()
                    save(path, data)
                chosen_target = play_label(data.get('inFlightTarget', target_level))
                candidate = discover(page, source, writer, checkpoint, previous=pending, target_level=chosen_target)
                data.pop('pending', None)
                duplicate = any(c['source'] == source and c['group'] == candidate['group'] for c in data['candidates'])
                if not duplicate:
                    data['candidates'].append(candidate)
                finish_source(source)
            except ValueError as error:
                old = data.pop('pending', None)
                if old:
                    data.setdefault('history', []).append(old)
                finish_source(source)
                issue = {'kind': 'candidate', 'reason': str(error)[:220]}
            except (RuntimeError, OSError) as error:
                # Keep the selected source even when generation failed before its first checkpoint.
                issue = {'kind': 'service', 'reason': str(error)[:220]}
        if issue:
            data['errors'] = [*data.get('errors', [])[-99:], issue]
        data['updatedAt'] = datetime.now(timezone.utc).isoformat()
        save(path, data)
        report(path.with_name(DEFAULT_REPORT.name), data)
        return issue


def resolve(path, candidate_digest, status, reason, *, reviewed_draft=None):
    """Record a human decision without deleting evidence or importing a question."""
    from tools.discover_football_lists import digest as candidate_digest_for
    from tools.draft_daily_challenge import reviewable
    if (status not in {'reviewed', 'dismissed'} or not isinstance(reason, str)
            or not 10 <= len(reason.strip()) <= 1000):
        raise ValueError('A decision and substantive review reason are required.')
    if (status == 'reviewed') != (reviewed_draft is not None):
        raise ValueError('A reviewed decision requires the matching review draft.')
    with queue_lock(path):
        data = json.loads(path.read_text(encoding='utf-8'))
        if data.get('kind') != 'football-list-research' or not isinstance(data.get('candidates'), list):
            raise ValueError('Invalid list research queue.')
        matches = [c for c in data['candidates'] if c.get('digest') == candidate_digest]
        decisions = data.setdefault('decisions', {})
        if len(matches) != 1 or candidate_digest in decisions or candidate_digest_for(matches[0]) != candidate_digest:
            raise ValueError('Candidate is missing, changed, ambiguous or already resolved.')
        candidate = matches[0]
        if reviewed_draft is not None:
            question = reviewed_draft.get('question', {}) if isinstance(reviewed_draft, dict) else {}
            revision = reviewed_draft.get('wordingRevision') if isinstance(reviewed_draft, dict) else None
            original_prompt = candidate.get('question', {}).get('prompt')
            original_note = candidate.get('question', {}).get('scopeNote', '')
            wording_matches = ((question.get('prompt') == original_prompt and question.get('scopeNote', '') == original_note)
                               if revision is None else isinstance(revision, dict)
                               and revision.get('originalPrompt') == original_prompt
                               and revision.get('originalScopeNote', '') == original_note
                               and revision.get('originalDigest') == candidate_digest)
            if (not isinstance(reviewed_draft, dict) or not reviewable(reviewed_draft)
                    or question.get('researchDigest') != candidate_digest
                    or question.get('source') != candidate.get('source')
                    or question.get('sourceList') != candidate.get('group')
                    or question.get('sourceDate') != candidate.get('sourceDate')
                    or not wording_matches
                    or [a.get('name') for a in question.get('answers', [])]
                       != [a.get('name') for a in candidate.get('question', {}).get('answers', [])]):
                raise ValueError('The reviewed draft does not match this research candidate.')
        decision = {'status': status, 'reason': reason.strip(),
                    'decidedAt': datetime.now(timezone.utc).isoformat(), 'candidateDigest': candidate_digest}
        if reviewed_draft is not None:
            decision['draftDigest'] = reviewed_draft['digest']
        decisions[candidate_digest] = decision
        save(path, data)
        report(path.with_name(DEFAULT_REPORT.name), data)
        return decision
