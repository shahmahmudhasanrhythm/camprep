"""Generate made-up question papers and mark schemes in Cambridge layout for testing.
All content is invented; syllabus code 9999 does not exist."""
import random
import sys
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

DOTS = " " + "." * 60

BANK = {
    "pressure": lambda r: [
        ("(a)", "Define pressure.", 1, ["force per unit area"], ["B1"], ["allow force / area", "reject force per area unit"]),
        ("(b)", f"A block of weight {r} N rests on an area of 0.{r%9+1} m². Calculate the pressure on the ground.", 2,
         ["p = F / A", f"= {r/((r%9+1)/10):.0f} Pa"], ["C1", "A1"], []),
        ("(c)", "Explain why a sharp knife cuts more easily than a blunt knife.", 2,
         ["smaller area of contact", "so greater pressure for the same force"], ["B1", "B1"], ["ignore references to strength"]),
    ],
    "kinematics": lambda r: [
        ("(a)", "State the difference between speed and velocity.", 1, ["velocity has direction, speed does not", "velocity is a vector quantity"], ["B1"], []),
        ("(b)(i)", f"A car accelerates uniformly from rest to {r} m/s in 5.0 s. Calculate the acceleration.", 2,
         ["a = (v - u) / t", f"= {r/5:.1f} m/s²"], ["C1", "A1"], ["allow ecf from wrong time"]),
        ("(b)(ii)", "Describe how the graph of velocity against time shows the distance travelled.", 1,
         ["area under the graph"], ["B1"], ["reject gradient"]),
    ],
    "waves": lambda r: [
        ("(a)", "State what is meant by the wavelength of a wave.", 1, ["distance between adjacent crests", "minimum distance between two points in phase"], ["B1"], []),
        ("(b)", f"A wave has frequency {r} Hz and wavelength 0.50 m. Calculate the speed of the wave.", 2,
         ["v = f λ", f"= {r*0.5:.1f} m/s"], ["C1", "A1"], []),
        ("(c)", "Suggest why the wave slows down when it enters shallow water.", 2,
         ["water is shallower so friction with the bed", "wavelength decreases while frequency stays the same"], ["B1", "B1"], []),
    ],
    "electricity": lambda r: [
        ("(a)", "Define resistance.", 1, ["ratio of potential difference to current"], ["B1"], ["allow V / I"]),
        ("(b)", f"A resistor has a potential difference of {r} V across it and a current of 2.0 A in it. Calculate its resistance.", 2,
         ["R = V / I", f"= {r/2:.1f} Ω"], ["C1", "A1"], ["unit required"]),
        ("(c)", "Explain why the resistance of a filament lamp increases as the current increases.", 3,
         ["temperature of the filament increases", "atoms vibrate more", "more collisions of electrons with atoms"], ["B1", "B1", "B1"], []),
    ],
}

SESSIONS = ["s22", "w22", "s23", "w23", "s24"]


def build(out: Path):
    out.mkdir(parents=True, exist_ok=True)
    ss = getSampleStyleSheet()
    for k, ses in enumerate(SESSIONS):
        rnd = random.Random(k)
        topics = rnd.sample(list(BANK), 3)
        qp_story = [Paragraph("Cambridge International AS & A Level", ss["Title"]),
                    Paragraph("PHYSICS 9999/21 Paper 2 Structured Questions", ss["Heading2"]),
                    Paragraph("1 hour 15 minutes", ss["Normal"]),
                    Paragraph("You must answer on the question paper. Use a black or dark blue pen.", ss["Normal"]),
                    Paragraph("Answer all questions.", ss["Normal"]),
                    Paragraph("The total mark for this paper is 18.", ss["Normal"]), PageBreak()]
        ms_rows = [["Question", "Answer", "Marks"]]
        for qn, t in enumerate(topics, 1):
            for j, (pid, text, marks, points, codes, guid) in enumerate(BANK[t](rnd.randint(6, 40))):
                prefix = f"{qn} " if j == 0 else ""
                pretty = pid.replace(")(", ") (")
                qp_story.append(Paragraph(f"{prefix}{pretty} {text}", ss["Normal"]))
                qp_story.append(Paragraph(DOTS + f" [{marks}]", ss["Normal"]))
                qp_story.append(Spacer(1, 8))
                ms_rows.append([f"{qn}{pid}", "\n".join(points + guid), "\n".join(codes)])
            qp_story.append(Paragraph("© UCLES 2023 9999/21/M/J/23 [Turn over", ss["Normal"]))
        qp_story += [PageBreak(), Paragraph("Permission to reproduce items where third-party owned material protected by "
                     "copyright is included has been sought and cleared where possible. The publisher will be pleased "
                     "to make amends at the earliest possible opportunity.", ss["Normal"])]
        SimpleDocTemplate(str(out / f"9999_{ses}_qp_21.pdf"), pagesize=A4).build(qp_story)

        tbl = Table(ms_rows, colWidths=[60, 330, 60])
        tbl.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, "black"), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        ms_story = [Paragraph("Generic Marking Principles", ss["Heading2"]),
                    Paragraph("Marks must be awarded positively. 1 These principles apply to all papers.", ss["Normal"]),
                    PageBreak(), tbl]
        SimpleDocTemplate(str(out / f"9999_{ses}_ms_21.pdf"), pagesize=A4).build(ms_story)
    print(f"wrote {2*len(SESSIONS)} PDFs to {out}")


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) > 1 else "sample_papers"))
