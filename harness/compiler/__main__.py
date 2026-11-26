import argparse
import json
from . import compile_project


def main():
    parser = argparse.ArgumentParser(description='Offline V2 Stage 1 compiler')
    parser.add_argument('--project', required=True)
    parser.add_argument('--case')
    args = parser.parse_args()
    try:
        results = compile_project(args.project, args.case)
    except (ValueError, KeyError, OSError) as exc:
        print(json.dumps({'passed': False, 'error': str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0 if all(r['passed'] for r in results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
