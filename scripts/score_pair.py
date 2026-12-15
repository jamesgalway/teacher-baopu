"""Export a checked pair, freeze it after approval, or reuse it without OMR."""
import argparse
from fractions import Fraction
import hashlib
import math
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET
import music21 as m
import build_verified_score as b
import score_trace

def files(stem):
    return [Path(str(stem)+suffix) for suffix in ('.musicxml','.mid')]

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def check(xml):
    tree=ET.parse(xml)
    parts=tree.findall('part')
    ids=[p.get('id') for p in parts]
    if not ids or len(set(ids))!=len(ids) or ids!=[e.get('id') for e in tree.findall('part-list/score-part')]:
        raise ValueError('Check part list')
    parsed=m.converter.parse(xml,forceSource=True)
    if len(parsed.parts)!=len(parts):
        raise ValueError('Part count changed')
    align=None
    for part,actual in zip(parts,parsed.parts):
        active=set()
        beats=div=None
        lengths=[]
        for bar,read in zip(part.findall('measure'),actual.getElementsByClass(m.stream.Measure),strict=True):
            where=f"{part.get('id')} m{bar.get('number')}"
            cursor=extent=Fraction()
            for el in bar:
                if el.tag=='attributes':
                    div=int(el.findtext('divisions',str(div or 0)))
                    for time in el.findall('time'):
                        beats=sum(Fraction(4*sum(map(int,x.text.split('+'))),int(y.text))
                                  for x,y in zip(time.findall('beats'),time.findall('beat-type'),strict=True))
                if el.tag not in ('note','backup','forward'):continue
                if not div:raise ValueError(where+' missing divisions')
                if el.find('grace') is None:
                    q=Fraction(int(el.findtext('duration','0')),div)
                    if q<=0:raise ValueError(where+' duration')
                    if el.find('chord') is None:cursor+=-q if el.tag=='backup' else q
                    if cursor<0:raise ValueError(where+' backup')
                    extent=max(extent,cursor)
                if el.tag!='note':continue
                pitch=tuple(el.findtext('pitch/'+k,'0') for k in ('step','alter','octave'))
                for tag in ('tie','notations/slur','notations/slide','notations/glissando'):
                    for sign in el.findall(tag):
                        key=(tag,sign.get('number','1'),(el.findtext('voice','1'),pitch) if tag=='tie' else ())
                        typ=sign.get('type')
                        if typ=='continue':continue
                        if typ not in ('start','stop') or (key in active)==(typ=='start'):
                            raise ValueError(where+' unmatched '+tag)
                        if typ=='start':active.add(key)
                        else:active.remove(key)
                if sorted(t.get('type') for t in el.findall('tie'))!=sorted(t.get('type') for t in el.findall('notations/tied') if t.get('type') in ('start','stop')):
                    raise ValueError(where+' tie/tied mismatch')
            if not extent or not beats or extent>beats or (extent<beats and bar.get('implicit')!='yes'):
                raise ValueError(f'{where} duration {extent} expected {beats}, check pickup')
            if abs(float(read.duration.quarterLength)-float(extent))>1e-6:raise ValueError(where+' readback')
            lengths.append((bar.get('number'),extent))
        if active:raise ValueError(f'{where} open marks {active}')
        if not lengths or align is not None and lengths!=align:raise ValueError('Part alignment')
        align=lengths
    print(len(parts),'parts',len(align),'bars',len(tree.findall('.//notations/*')),'notation elements')
    return parsed

def verify_midi(path):
    f=m.midi.MidiFile()
    f.open(str(path))
    try:f.read()
    finally:f.close()
    count=sum(e.isNoteOn() for t in f.tracks for e in t.events if not e.isDeltaTime())
    if not count:raise ValueError('Empty MIDI')
    print(count,'MIDI note-ons')

def build(source,xml,mid,program):
    if source.suffix.lower() in ('.musicxml','.xml'):
        shutil.copyfile(source,xml)
        parsed=check(xml)
        if ET.parse(xml).find('.//repeat') is not None:parsed=parsed.expandRepeats()
        for part in parsed.parts:
            if program is not None:
                for inst in list(part.recurse().getElementsByClass(m.instrument.Instrument)):
                    inst.activeSite.remove(inst)
                part.insert(0,m.instrument.instrumentFromMidiProgram(program))
        parsed.write('midi',fp=mid)
        print('Check grace notes, ornaments and playback against the original XML.')
    elif source.suffix.lower()=='.json':
        data=json.loads(source.read_text(encoding='utf-8-sig'))
        for src in data.get('parts') or [data]:
            if src.get('clef',data.get('clef','treble')) not in ('treble','bass'):
                raise ValueError('Use explicit MusicXML for other clefs')
            for rec in src['measures']:
                if set(rec)-set('number events repeat_start repeat_end pickup incomplete key_tonic fifths'.split()):
                    raise ValueError(f"m{rec['number']} use explicit MusicXML for extra bar fields")
                for ev in rec['events']:
                    if ev.get('pitches') and (ev.get('tie_start') or ev.get('tie_stop')):
                        raise ValueError('Use explicit MusicXML for per-pitch chord ties')
                    if ev.get('rest') and ev.get('tuplet'):
                        raise ValueError('Use explicit MusicXML for tuplet rests')
        resolved,issues=b.validate_and_resolve(data)
        if issues:raise ValueError(issues)
        groups=resolved if data.get('parts') else [{'measures':resolved}]
        for group in groups:
            for bar in group['measures']:
                for ev in bar['events']:
                    extra=set(ev)-set('pitch pitches type dots rest step octave alter duration_ticks quarters chord_notes finger fingers jianpu tie_start tie_stop slur_start slur_stop tuplet tuplet_start tuplet_stop grace steal_quarters trill trill_turn dynamic fermata staccato'.split())
                    if extra:raise ValueError(f"m{bar['number']} preserve {sorted(extra)} in MusicXML before exporting")
        tree=b.build_musicxml(data,resolved)
        playback=m.stream.Score()
        for part,src,group in zip(tree.findall('part'),data.get('parts') or [data],resolved if data.get('parts') else [{'measures':resolved}],strict=True):
            div=math.lcm(480,*(ev['quarters'].denominator for bar in group['measures'] for ev in bar['events']))
            part.find('measure/attributes/divisions').text=str(div)
            for bar,rec,rm in zip(part.findall('measure'),src['measures'],group['measures'],strict=True):
                if rec.get('pickup') or rec.get('incomplete'):bar.set('implicit','yes')
                notes=iter(bar.findall('note'))
                for ev,real in zip(rec['events'],rm['events'],strict=True):
                    for j in range(len(ev.get('pitches') or [None])):
                        note=next(notes)
                        token=(ev.get('pitches') or [ev.get('pitch')])[j]
                        if token and not ev.get('jianpu'):
                            explicit=b.parse_pitch_token(token)[1]
                            if explicit is not None:
                                accidental=ET.Element('accidental')
                                accidental.text={-2:'flat-flat',-1:'flat',0:'natural',1:'sharp',2:'double-sharp'}[explicit]
                                note.insert(list(note).index(note.find('type'))+1+len(note.findall('dot')),accidental)
                        if not ev.get('grace'):note.find('duration').text=str(int(div*real['quarters']))
                        ties=sorted(note.findall('tie'),key=lambda t:t.get('type')=='start')
                        if ties:
                            for t in ties:note.remove(t)
                            notation=note.find('notations')
                            if notation is None:notation=ET.SubElement(note,'notations')
                            for k,t in enumerate(ties):
                                note.insert(list(note).index(note.find('duration'))+1+k,t)
                                notation.insert(k,ET.Element('tied',dict(t.attrib)))
                        if j==0:
                            for field,path in [('staccato','notations/articulations/staccato'),('trill','notations/ornaments/trill-mark'),('fermata','notations/fermata'),('grace','grace')]:
                                if ev.get(field) and note.find(path) is None:raise ValueError('Lost '+field)
            gm=src.get('program',program)
            if gm not in range(128):raise ValueError('Set --program or per-part program (0..127)')
            bars=[]
            for bar in group['measures']:
                events=[]
                for ev in bar['events']:
                    if ev.get('staccato') and not any(ev.get(k) for k in ('grace','tie_start','tie_stop','trill')) and not (events and events[-1].get('grace')):
                        half=ev['quarters']/2
                        events.extend([dict(ev,quarters=half),dict(rest=True,quarters=half)])
                    else:events.append(ev)
                bars.append(dict(bar,events=events))
            p=b._render_part_to_m21(bars,data.get('fifths',0),data.get('beats',4),data.get('beat_type',4),data.get('tempo',92),'piano',expand_repeats=True)
            p.remove(p.getElementsByClass(m.instrument.Instrument).first())
            p.insert(0,m.instrument.instrumentFromMidiProgram(gm))
            playback.insert(0,p)
        ET.indent(tree)
        tree.write(xml,encoding='utf-8',xml_declaration=True)
        score_trace.compare(xml,data,groups)
        check(xml)
        playback.write('midi',fp=mid)
    else:raise ValueError('Expected JSON or uncompressed MusicXML')
    verify_midi(mid)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=['build','approve','reuse','check'])
    ap.add_argument('source',type=Path)
    ap.add_argument('target',type=Path,nargs='?')
    ap.add_argument('--original',type=Path)
    ap.add_argument('--draft',type=Path)
    ap.add_argument('--map',type=Path)
    ap.add_argument('--program',type=int,choices=range(128),metavar='0-127')
    args=ap.parse_args()
    src,dst=args.source,args.target
    if args.action=='check':check(src);return
    if not dst:ap.error('target required')
    if args.action=='approve':
        if not all((args.original,args.draft,args.map)):ap.error('approve requires --original --draft --map')
        frozen=files(src)
        hashes=list(map(digest,frozen))
        check(frozen[0]);verify_midi(frozen[1])
        if dst.exists():raise FileExistsError(dst)
        dst.parent.mkdir(parents=True,exist_ok=True)
        with TemporaryDirectory(dir=dst.parent) as tmp:
            staging=Path(tmp)/'archive'
            staging.mkdir()
            trace={}
            for label,path in [('original',args.original),('draft',args.draft),('locations',args.map)]:
                if not path.stat().st_size:raise ValueError('Empty '+label)
                target=staging/(label+path.suffix)
                shutil.copyfile(path,target)
                trace[target.name]=dict(name=path.name,sha256=digest(target))
            for a,bp in zip(frozen,files(staging/'master')):shutil.copyfile(a,bp)
            if list(map(digest,files(staging/'master')))!=hashes:raise ValueError('Files changed')
            score_trace.locations(staging/'master.musicxml',staging/('locations'+args.map.suffix))
            rebuilt=files(Path(tmp)/'again')
            build(staging/('draft'+args.draft.suffix),*rebuilt,args.program)
            if list(map(digest,rebuilt))!=hashes:raise ValueError('Pair differs from reviewed source')
            record=dict(version=dst.name,sha256=hashes,source=trace,program=args.program,engine='3.1')
            (staging/'approved.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
            staging.rename(dst)
        return
    dst.parent.mkdir(parents=True,exist_ok=True)
    targets=files(dst)
    if any(p.exists() for p in targets):raise FileExistsError('Choose an unused output stem')
    with TemporaryDirectory(dir=dst.parent) as tmp:
        pair=files(Path(tmp)/'copy')
        if args.action=='build':build(src,*pair,args.program)
        else:
            rec=json.loads((src/'approved.json').read_text(encoding='utf-8'))
            for name,info in rec['source'].items():
                if Path(name).name!=name or digest(src/name)!=info['sha256']:raise ValueError('Source changed')
            for a,bp in zip(files(src/'master'),pair):shutil.copyfile(a,bp)
            if rec['sha256']!=list(map(digest,pair)):raise ValueError('Approved pair changed')
        for a,bp in zip(pair,targets):a.rename(bp)

if __name__=='__main__':main()
