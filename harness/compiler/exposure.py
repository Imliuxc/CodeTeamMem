"""Content-based exposure for compiler-controlled facts and Python parameter diffs."""
import re


def event_text(event):
    return '\n'.join(event.get(key, '') for key in ('must_express', 'diff', 'text', 'log'))


def revealed_values(event, slot):
    text = event_text(event)
    found = {}
    for attr, spec in slot['attributes'].items():
        values = []
        for value in spec['values']:
            literal = (r"['\"]" + re.escape(value) + r"['\"]" if isinstance(value, str)
                       else re.escape(str(value)) + r'(?![\d.])')
            assignment = r"(?:['\"]" + re.escape(attr) + r"['\"]\s*:|\b" + re.escape(attr) + r'\s*=)\s*' + literal
            phrases = [spec['phrases'][value], *spec.get('exposure_phrases', {}).get(value, [])]
            if any(phrase in text for phrase in phrases) or re.search(assignment, text):
                values.append(value)
        found[attr] = values
    return found


def exposure_report(events, slot, line, maximum):
    rows = []
    for event in events:
        found = revealed_values(event, slot)
        points = {mp: dict(attr=p['attr'], value=p['value'])
                  for mp, p in line['memory_points'].items() if p['value'] in found[p['attr']]}
        rows.append(dict(event_id=event['event_id'], role=event['role'], kind=event['kind'],
                         exposed_points=points, count=len(points), passed=len(points) <= maximum))
    return dict(limit=maximum, events=rows, worst_event=max(rows, key=lambda r: r['count'], default=None))
