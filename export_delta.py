"""Compare two local ChatGPT exports. Emit only candidate IDs and counts."""
from argparse import ArgumentParser
from hashlib import sha256
from json import dumps
from pathlib import Path
from external_sources import chat_export


def index(path):
    result = {}
    for sid, _, _, turns in chat_export(path):
        seen = result.setdefault(sid, set())
        for role, anchor, body in turns:
            if body.strip():
                seen.add((role, anchor, sha256(body.encode()).digest()))
    return result


def candidates(old, new):
    for sid, turns in new.items():
        delta = turns - old.get(sid, set())
        if delta:
            yield dict(session=sid, new_session=sid not in old,
                       user=sum(x[0] == 'user' for x in delta),
                       assistant=sum(x[0] == 'assistant' for x in delta))


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('previous', type=Path)
    parser.add_argument('current', type=Path)
    args = parser.parse_args()
    for row in candidates(index(args.previous), index(args.current)):
        print(dumps(row))
