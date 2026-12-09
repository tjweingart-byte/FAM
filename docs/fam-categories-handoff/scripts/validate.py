#!/usr/bin/env python3
"""Checks the handoff data files against each other and against the current tree export.

Usage (from the bundle root):
    python3 scripts/validate.py
    python3 scripts/validate.py --export path/to/a-newer-export.csv

Standard library only. Exit code 1 if any check fails.
"""
import argparse, csv, json, os, re, sys, collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ap = argparse.ArgumentParser()
ap.add_argument('--export', default=os.path.join(ROOT, 'source', 'current-tree-export-2026-12-08.csv'))
ap.add_argument('--max-depth', type=int, default=3)
args = ap.parse_args()

def rd(name):
    with open(os.path.join(ROOT, 'data', name), encoding='utf-8') as f:
        return list(csv.DictReader(f))

def key(s):
    return re.sub(r'[^a-z0-9]+', ' ', s.lower().replace("'", '').replace('’', '')).strip()

fails = 0
def check(ok, label, detail=''):
    global fails
    print(('PASS  ' if ok else 'FAIL  ') + label + (('  ->  ' + str(detail)) if (detail and not ok) else ''))
    if not ok: fails += 1

tree = json.load(open(os.path.join(ROOT, 'data', 'categories-tree.json'), encoding='utf-8'))
nodes = []
def walk(n, parent):
    nodes.append((n, parent))
    for c in n['children']: walk(c, n)
for c in tree['categories']: walk(c, None)
by_id = {n['id']: n for n, _ in nodes}
by_key = {n['key']: n for n, _ in nodes}
flat = rd('categories-tree.csv'); mig = rd('migration-map.csv'); ali = rd('aliases.csv'); fol = rd('followed-nodes.csv')
with open(args.export, encoding='utf-8') as f:
    old = [r for r in csv.DictReader(f) if r.get('node')]

# --- tree shape
check(len(by_id) == len(nodes), 'node ids are unique')
check(len(by_key) == len(nodes), 'node keys are unique')
check(all(n['key'] == key(n['name']) for n, _ in nodes), 'every key follows the key rule')
check(all((p is None) == (n['kind'] == 'category') for n, p in nodes), 'only categories sit at the top level (no orphans)')
check(all(n['depth'] == (0 if p is None else p['depth'] + 1) for n, p in nodes), 'stored depth matches position')
check(max(n['depth'] for n, _ in nodes) <= args.max_depth, 'nothing deeper than %d levels' % args.max_depth)
single = [n['id'] for n, _ in nodes if len(n['children']) == 1 and n['children'][0]['kind'] != 'place']
check(not single, 'no single-child branches (place nodes exempt)', single)
check(all(n['parent_id'] == (p['id'] if p else None) for n, p in nodes), 'parent_id matches nesting')
check(len(flat) == len(nodes) and {r['id'] for r in flat} == set(by_id), 'flat CSV lists the same nodes as the JSON')
teams = collections.Counter(p['name'] for n, p in nodes if p and p['name'] in ('NFL', 'NBA', 'MLB', 'NHL'))
check(dict(teams) == {'NFL': 32, 'NBA': 30, 'MLB': 30, 'NHL': 32}, 'league team counts are 32/30/30/32', dict(teams))

# --- migration covers the export
old_names = [r['node'] for r in old]
check(len(set(old_names)) == len(old_names), 'export node names are unique')
check(sorted(r['old_node'] for r in mig) == sorted(old_names), 'every exported node appears in the migration map exactly once',
      sorted(set(old_names) ^ {r['old_node'] for r in mig})[:10])
check(all(r['action'] in ('keep', 'rename', 'merge', 'remove') for r in mig), 'actions are keep/rename/merge/remove')
live = [r for r in mig if r['action'] != 'remove']
check(all(r['new_id'] in by_id for r in live), 'every migration target exists in the tree', [r['old_node'] for r in live if r['new_id'] not in by_id][:10])
donors = collections.Counter(r['new_id'] for r in mig if r['id_donor'] == 'yes')
need = {n['id'] for n, p in nodes if p is not None and n['merged_from']}
check(set(donors) == need and all(v == 1 for v in donors.values()), 'every non-new topic has exactly one id donor')
check(all(sorted(n['merged_from']) == sorted(r['old_node'] for r in live if r['new_id'] == n['id']) for n, _ in nodes), 'merged_from in the tree matches the migration map')
old_eps = sum(int(r['episodes']) for r in old); kept_eps = sum(n['episodes_carried'] for n, _ in nodes)
lost_eps = sum(int(r['episodes']) for r in mig if r['action'] == 'remove')
check(old_eps == kept_eps + lost_eps, 'episodes add up (%d = %d carried + %d on removed nodes)' % (old_eps, kept_eps, lost_eps))
old_fol = sum(int(r['listeners']) for r in old); kept_fol = sum(n['followers_carried'] for n, _ in nodes)
lost_fol = sum(int(r['listeners']) for r in mig if r['action'] == 'remove')
check(old_fol == kept_fol + lost_fol, 'follows add up (%d = %d carried + %d on removed nodes)' % (old_fol, kept_fol, lost_fol))
check(sorted(r['old_node'] for r in fol) == sorted(r['node'] for r in old if int(r['listeners']) > 0), 'followed-nodes.csv lists every node that has followers')

# --- aliases
a_names = [r['alias'] for r in ali]
check(len(set(a_names)) == len(a_names), 'each alias points to one node')
check(all(r['node_id'] in by_id for r in ali), 'every alias target exists')
clash = [r['alias'] for r in ali if r['alias'] in by_key and by_key[r['alias']]['id'] != r['node_id']]
check(not clash, "no alias equals another node's key", clash)
check(all(r['alias'] == key(r['alias']) for r in ali), 'aliases are stored normalized')

print()
print('%d categories, %d nodes below them, %d aliases (%d need review), %d old nodes mapped' % (
    len(tree['categories']), len(nodes) - len(tree['categories']), len(ali), sum(1 for r in ali if r['needs_review'] == 'yes'), len(mig)))
print('RESULT: ' + ('all checks passed' if not fails else '%d check(s) failed' % fails))
sys.exit(1 if fails else 0)
