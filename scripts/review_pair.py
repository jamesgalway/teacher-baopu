"""Export the checked transcription as MusicXML and a plain listening copy."""
import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
import xml.etree.ElementTree as ET
import music21 as m
from build_verified_score import validate_and_resolve, build_musicxml

ROOT=Path(__file__).resolve().parents[1]

def export(source, dest, program=None, name=None, sf=None):
    score=json.loads(source.read_text(encoding="utf-8-sig"))
    if name and not score.get("parts"):
        score["part_name"]=name
    resolved, issues=validate_and_resolve(score)
    if issues:
        raise ValueError(issues)
    tree=build_musicxml(score,resolved)
    parts=tree.findall("part")
    numbers=[[bar.get("number") for bar in p.findall("measure")] for p in parts]
    if not numbers[0] or any(row!=numbers[0] for row in numbers):
        raise ValueError("Part measures do not align")
    for part,src in zip(parts,score.get("parts") or [score]):
        for bar,rec in zip(part.findall("measure"),src["measures"]):
            if rec.get("pickup"):
                bar.set("implicit","yes")
            for note in bar.findall("note"):
                ties=sorted(note.findall("tie"),key=lambda t:t.get("type")=="start")
                if not ties:continue
                notation=note.find("notations")
                if notation is None:notation=ET.SubElement(note,"notations")
                for tie in ties:note.remove(tie)
                at=list(note).index(note.find("duration"))+1
                for k,tie in enumerate(ties):
                    note.insert(at+k,tie)
                    if notation.find("tied[@type='%s']"%tie.get("type")) is None:
                        notation.insert(k,ET.Element("tied",dict(tie.attrib)))
    tmp=ROOT/"tmp"
    tmp.mkdir(exist_ok=True)
    fs=shutil.which("fluidsynth") or next(tmp.rglob("fluidsynth.exe"),None)
    sf=sf or next(tmp.rglob("GeneralUser-GS.sf2"),None)
    if not fs or not sf:raise RuntimeError("FluidSynth or SoundFont missing")
    with tempfile.TemporaryDirectory(dir=tmp) as folder:
        w=Path(folder)
        xml=w/"score.musicxml"
        ET.indent(tree,space="  ")
        tree.write(xml,encoding="utf-8",xml_declaration=True)
        parsed=m.converter.parse(xml,forceSource=True)
        if len(parsed.parts)!=len(parts):raise ValueError("Part count changed")
        for part,original in zip(parsed.parts,parts):
            measures=list(part.getElementsByClass(m.stream.Measure))
            if len(measures)!=len(numbers[0]):raise ValueError("Measure count changed")
            div=1
            for bar,measure in zip(original.findall("measure"),measures):
                div=int(bar.findtext("attributes/divisions",str(div)))
                duration=sum(int(n.findtext("duration","0")) for n in bar.findall("note") if n.find("chord") is None)
                if abs(float(measure.duration.quarterLength)-duration/div)>0.0001:
                    raise ValueError("Duration changed: "+bar.get("number"))
            if program is not None:
                for inst in list(part.recurse().getElementsByClass(m.instrument.Instrument)):
                    inst.activeSite.remove(inst)
                part.insert(0,m.instrument.instrumentFromMidiProgram(program))
        if tree.find(".//repeat") is not None:parsed=parsed.expandRepeats()
        parsed.write("midi",fp=w/"play.mid")
        def run(*args):subprocess.run(args,check=True,stdout=subprocess.DEVNULL)
        run(fs,"-ni","-F",w/"play.wav","-r","44100",sf,w/"play.mid")
        run("ffmpeg","-v","error","-i",w/"play.wav","-af","loudnorm=I=-17:TP=-1.5:LRA=9","-ar","44100","-b:a","192k",w/"play.mp3")
        run("ffmpeg","-v","error","-xerror","-i",w/"play.mp3","-f","null","-")
        dest.parent.mkdir(parents=True,exist_ok=True)
        for src,ext in [(xml,".musicxml"),(w/"play.mp3",".mp3")]:
            shutil.copyfile(src,dest.parent/(dest.name+ext))
        print(dest.name,len(parts),len(numbers[0]),(w/"play.mp3").stat().st_size,flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("source",type=Path)
    p.add_argument("dest",type=Path,help="Output stem")
    p.add_argument("--program",type=int,choices=range(128),metavar="0-127")
    p.add_argument("--name")
    p.add_argument("--sf",type=Path)
    export(**vars(p.parse_args()))
