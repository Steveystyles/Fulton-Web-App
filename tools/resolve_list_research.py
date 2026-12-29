"""Record a list-research decision without importing anything."""
import argparse
import json
from pathlib import Path

from tools.maintain_list_research import resolve


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--queue', type=Path, required=True)
    parser.add_argument('--candidate-digest', required=True)
    parser.add_argument('--decision', choices=('reviewed', 'dismissed'), required=True)
    parser.add_argument('--reason', required=True)
    parser.add_argument('--draft', type=Path, help='Matching reviewed draft, required for reviewed')
    args = parser.parse_args()
    if (args.decision == 'reviewed') != bool(args.draft):
        parser.error('A reviewed decision requires --draft; dismissal does not use it.')
    draft = None
    if args.draft:
        document = json.loads(args.draft.read_text(encoding='utf-8'))
        if document.get('version') != 1 or len(document.get('drafts', [])) != 1:
            raise ValueError('Expected a file containing one reviewed draft.')
        draft = document['drafts'][0]
    decision = resolve(args.queue, args.candidate_digest, args.decision, args.reason, reviewed_draft=draft)
    print(f"Recorded {decision['status']}; no question was imported.")


if __name__ == '__main__':
    main()
