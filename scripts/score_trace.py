"""Compare written MusicXML with resolved events and locate the source of each bar."""
from pathlib import Path
from fractions import Fraction
import xml.etree.ElementTree as ET
import json

def compare(xml,data,groups):
    tree=ET.parse(xml)
    for part,group in zip(tree.findall('part'),groups,strict=True):
        key=data.get('fifths',0)
        for bar,rec in zip(part.findall('measure'),group['measures'],strict=True):
            loc=f"{part.get('id')} m{rec['number']}"
            def match(field,actual,expected):
                if actual!=expected:raise ValueError(f'{loc} {field}: {actual} != {expected}')
            match('number',bar.get('number'),str(rec['number']))
            if bar.find('attributes/divisions') is not None:
                div=int(bar.findtext('attributes/divisions'))
                match('clef',bar.findtext('attributes/clef/sign'),'F' if group.get('clef',data.get('clef'))=='bass' else 'G')
                match('meter',(bar.findtext('attributes/time/beats'),bar.findtext('attributes/time/beat-type')),(str(data.get('beats',4)),str(data.get('beat_type',4))))
            key=int(bar.findtext('attributes/key/fifths',str(key)))
            match('key',key,rec['fifths'])
            for flag,direction in [('repeat_start','forward'),('repeat_end','backward')]:
                match(flag,bar.find(f"barline/repeat[@direction='{direction}']") is not None,bool(rec.get(flag)))
            notes=iter(bar.findall('note'))
            match('dynamics',[x.tag for x in bar.findall('direction/direction-type/dynamics/*')],[e['dynamic'].strip().lower() for e in rec['events'] if e.get('dynamic')])
            for num,e in enumerate(rec['events'],1):
                loc=f"{part.get('id')} m{rec['number']} event {num}"
                for j,c in enumerate(e.get('chord_notes') or [e]):
                    n=next(notes,None)
                    if n is None:raise ValueError(loc+' missing note')
                    match('chord',n.find('chord') is not None,j>0)
                    match('rest',n.find('rest') is not None,bool(e.get('rest')))
                    if not e.get('rest'):
                        match('pitch',(n.findtext('pitch/step'),int(n.findtext('pitch/alter','0')),int(n.findtext('pitch/octave'))),(c['step'],c['alter'],c['octave']))
                    match('type',n.findtext('type'),e['type'])
                    match('dots',len(n.findall('dot')),int(e.get('dots',0)))
                    token=(e.get('pitches') or [e.get('pitch')])[j]
                    if token and not e.get('jianpu'):
                        sign=token.strip()[1:].rstrip('0123456789-')
                        match('printed accidental',n.findtext('accidental'),{'':None,'n':'natural','♮':'natural','#':'sharp','##':'double-sharp','b':'flat','bb':'flat-flat'}[sign])
                    match('duration',Fraction(int(n.findtext('duration','0')),div),e['quarters'])
                    match('finger',n.findtext('notations/technical/fingering',''),str(c.get('finger') or '').strip())
                    match('grace',n.find('grace') is not None,bool(e.get('grace')))
                    if e.get('grace'):match('slash',n.find('grace').get('slash'),'no' if e['grace']=='appoggiatura' else 'yes')
                    match('tuplet',[int(x.text) for x in n.findall('time-modification/*')],list(e.get('tuplet') or []))
                    for k,path in [('slur','notations/slur'),('tie','tie'),('tuplet','notations/tuplet')]:
                        for typ in ('start','stop'):
                            match(k+typ,n.find(f"{path}[@type='{typ}']") is not None,j==0 and bool(e.get(k+'_'+typ)))
                    for k,path in [('staccato','articulations/staccato'),('fermata','fermata'),('trill','ornaments/trill-mark')]:
                        match(k,n.find('notations/'+path) is not None,j==0 and bool(e.get(k)))
            match('extra note',next(notes,None),None)

def locations(xml,path):
    wanted=[(p.get('id'),bar.get('number')) for p in ET.parse(xml).findall('part') for bar in p.findall('measure')]
    rows=json.loads(path.read_text(encoding='utf-8-sig'))
    seen=set()
    for row in rows:
        if not all(str(row.get(k) or '').strip() for k in ('part','page','system','bars','voice','marks')):
            raise ValueError('Missing part/page/system/bars/voice/marks')
        if not isinstance(row['bars'],list) or not row['bars'] or row.get('reviewed') is not True:
            raise ValueError('Unreviewed line or empty bar list')
        for num in row['bars']:
            key=(row['part'],str(num))
            if key in seen:raise ValueError(f'Duplicate source location {key}')
            seen.add(key)
    if len(seen)!=len(wanted) or seen!=set(wanted):raise ValueError('Check source coverage '+str(seen^set(wanted)))
    return rows
