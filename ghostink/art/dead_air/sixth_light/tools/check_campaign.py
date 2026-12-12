"""Run with Python 3. No third-party dependencies."""
import json, random, struct
from pathlib import Path
root=Path(__file__).resolve().parents[1]
campaign=json.loads((root/'data/campaign.json').read_text())
maps=campaign['maps'];events=campaign['events']
links=[]
for k,m in maps.items():
    for e in m['edges']:
        links.append(((k,e['a']),(k,e['b']),set(e['requires'])))
for t in campaign['transfers']:
    links.append((tuple(t['a']),tuple(t['b']),set(t['requires'])))
nodes={(k,n) for k,m in maps.items() for n in m['nodes']}
assert all(a in nodes and b in nodes for a,b,_ in links)
assert sorted(v['event'] for m in maps.values() for v in m['nodes'].values() if 'event' in v)==sorted(events)
def reachable(flags):
    seen={tuple(campaign['spawn'])}
    while True:
        old=len(seen)
        for a,b,req in links:
            if req<=flags and (a in seen or b in seen):seen.update((a,b))
        if old==len(seen):return seen
def choices(flags,done):
    options=set()
    for m,n in reachable(flags):
        e=maps[m]['nodes'][n].get('event')
        if e and e not in done and set(events[e]['requires'])<=flags:options.add(e)
    return sorted(options)
def play(seed):
    flags=set();done=set();rng=random.Random(seed)
    while opt:=choices(flags,done):
        e=rng.choice(opt);obj=events[e]
        if e=='assemble_chart':assert len([x for x in flags if x.startswith('friend_')])==5
        if e=='ignite':assert len([x for x in flags if x.startswith('lens_')])==7
        if e=='release_boss':assert len([x for x in flags if x.startswith('lesson_')])==4
        if e=='ending':assert len([x for x in flags if x.startswith('lesson_')])==5
        flags.update(obj['grants']);done.add(e)
    assert 'home' in flags and done==set(events) and reachable(flags)==nodes
for seed in range(80):play(seed)
assert choices(set(),set())==['first_duel']
for e in events.values():
    if 'deck' in e:
        assert len(e['deck'])==len(set(e['deck']))
        assert all(0<=n<=11 for n in e['deck']+[e['first_win_card']])
    for k in ('art','friend_portrait'):
        if k in e: assert (root/e[k]).is_file()
for p in (root/'maps').glob('*.png'):
    b=p.read_bytes();assert struct.unpack('>II',b[16:24])==(400,300) and b[24]==1
print(f'{len(maps)} maps, {len(nodes)} locations, {sum("deck" in e for e in events.values())} duels; 80 full progression orders passed.')
