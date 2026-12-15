"""Corrections to the built-in question bank, so every question makes sense on its own (versions 35 and 36).
Each one names the test, the question, the wording it replaces and the new wording. At start-up each correction is applied once, through the
safe edit path (qversions): never to a test that's in use (it waits for the next start), never over wording a parent has changed, and with a
new version where the test has past attempts, so past answers keep what they answered."""
import json
from . import qversions

NICHROME = ("Priya and Tom held a nichrome wire at three positions in a roaring Bunsen flame and timed how long it took to glow red.\n\n"
            "Results (time to glow red, in seconds):\nA, base of the inner blue cone: Priya 4.20, Tom 3.80\nB, just above the inner blue cone: Priya 1.10, Tom 0.90\n"
            "C, top of the outer flame: Priya 2.40, Tom 2.60")
JOSH = ("Josh timed paper helicopters falling 2 m, three times for each wing length.\n\n4 cm wings: 1.2 s, 1.4 s, 1.3 s\n6 cm wings: 1.8 s, 1.7 s, 1.9 s\n"
        "8 cm wings: 2.3 s, 2.5 s, 2.4 s\n10 cm wings: 2.9 s, 1.6 s, 3.1 s\n12 cm wings: 3.5 s, 3.6 s, 3.4 s")
LENSES = "On the school microscope the eyepiece is ×10, the yellow objective lens is ×10 and the blue objective lens is ×40."
MAGS = "Four students look at onion cells. Calculate each student’s total magnification."
LENSES3 = "On the school microscope the eyepiece is ×10 and the objective lenses are colour-coded: red ×4, yellow ×10 and blue ×40."
DIAGRAMS = "The three images show three experiments: one as a scientific diagram, one as a scientific diagram with some non-scientific parts, and one as a drawing."

# (id, subject, test code, question, field, old wording (or None: only fill an empty field), new wording)
FIXES = [
    ("b-3b-2", "Biology", "Homework 3B", "Q2", "text", "Which student in Q1 sees the cells at the highest magnification?",
     "Four students look at onion cells. Mia uses a ×10 eyepiece and a ×40 objective; Leo uses a ×15 eyepiece and a ×4 objective; Ava uses a ×5 eyepiece and a ×40 objective; "
     "Sam uses a ×10 eyepiece and a ×10 objective. Which student sees the cells at the highest magnification?"),
    ("b-3b-1a", "Biology", "Homework 3B", "Q1a", "shared", "Calculate each student’s total magnification.", MAGS),
    ("b-3b-1b", "Biology", "Homework 3B", "Q1b", "shared", "Calculate each student’s total magnification.", MAGS),
    ("b-3b-1c", "Biology", "Homework 3B", "Q1c", "shared", "Calculate each student’s total magnification.", MAGS),
    ("b-3b-1d", "Biology", "Homework 3B", "Q1d", "shared", "Calculate each student’s total magnification.", MAGS),
    ("b-3a-4", "Biology", "Homework 3A", "Q4", "shared", None, LENSES),
    ("b-3b-4", "Biology", "Homework 3B", "Q4", "shared", None, LENSES),
    ("b-pt2-10", "Biology", "Practice Test 2", "Q10", "text", "Sam could not see any mitochondria. Explain why.",
     "Sam looked at his onion cells with the school light microscope but could not see any mitochondria. Explain why."),
    ("c-5b-2", "Chemistry", "Activity 5B", "Q2", "shared", None, NICHROME),
    ("c-5b-3", "Chemistry", "Activity 5B", "Q3", "shared", None, NICHROME),
    ("c-5b-4a", "Chemistry", "Activity 5B", "Q4a", "shared", "Name the variables in this investigation.", NICHROME + "\n\nName the variables in this investigation."),
    ("c-5b-4b", "Chemistry", "Activity 5B", "Q4b", "shared", "Name the variables in this investigation.", NICHROME + "\n\nName the variables in this investigation."),
    ("c-5b-4c", "Chemistry", "Activity 5B", "Q4c", "shared", "Name the variables in this investigation.", NICHROME + "\n\nName the variables in this investigation."),
    ("c-5b-5", "Chemistry", "Activity 5B", "Q5", "shared", None, NICHROME),
    ("c-5b-6", "Chemistry", "Activity 5B", "Q6", "shared", None, NICHROME),
    ("c-5a-3", "Chemistry", "Homework 5A", "Q3", "text", "Priya repeats the investigation using a gentle blue flame instead of a roaring flame. Predict what will happen to her times, and explain why.",
     "Priya timed how long a nichrome wire took to glow red at different positions in a roaring Bunsen flame. She repeats the investigation using a gentle blue flame "
     "instead of a roaring flame. Predict what will happen to her times, and explain why."),
    ("c-5a-5", "Chemistry", "Homework 5A", "Q5", "text", "Give **two** reasons why each position is tested by two people and a mean is calculated.",
     "In the nichrome wire investigation, each position in the flame is timed by two people and a mean is calculated. Give **two** reasons why."),
    ("c-5b2-2", "Chemistry", "Homework 5B", "Q2", "text", "Predict which flame will heat the water fastest, and explain why.",
     "Yellow, gentle blue and roaring blue flames are each used to heat 50 cm³ of water. Predict which flame will heat the water fastest, and explain why."),
    ("c-5b2-3", "Chemistry", "Homework 5B", "Q3", "text", "Write the headings for a results table for your investigation, including units.",
     "Write the headings for a results table for an investigation into which flame (yellow, gentle blue or roaring blue) heats 50 cm³ of water fastest, including units."),
    ("c-5b2-4", "Chemistry", "Homework 5B", "Q4", "text", "Explain why the beaker heated by the yellow flame ends up with a black deposit underneath.",
     "Beakers of water are heated with different Bunsen flames. Explain why the beaker heated by the yellow flame ends up with a black deposit underneath."),
    ("c-6b-2s", "Chemistry", "Activity 6B", "Q2", "shared", None, DIAGRAMS),
    ("c-6b-2i", "Chemistry", "Activity 6B", "Q2", "images", None, "@Q1"),
    ("c-6b-3s", "Chemistry", "Activity 6B", "Q3", "shared", None, DIAGRAMS),
    ("c-6b-3i", "Chemistry", "Activity 6B", "Q3", "images", None, "@Q1"),
    ("c-6b-3t", "Chemistry", "Activity 6B", "Q3", "text", "List the equipment needed for each experiment.", "List the equipment needed for each of the three experiments in the images."),
    ("c-10a-5", "Chemistry", "Activity 10A", "Q5", "text", "State the temperature recorded when the thermometer reached a constant reading in the melting point experiment.",
     "In the melting point experiment, a boiling tube of crushed ice is surrounded by a mixture of ice and salt, and the temperature is read every minute. "
     "State the temperature you would expect the thermometer to show when its reading stays constant."),
    ("c-10a-6", "Chemistry", "Activity 10A", "Q6", "text", "Why is salt added to the ice surrounding the boiling tube?",
     "In the melting point experiment, why is salt added to the ice surrounding the boiling tube?"),
    ("c-11b-4a", "Chemistry", "Activity 11B", "Q4a", "shared", "Anomalous results.", JOSH + "\n\nAnomalous results."),
    ("c-11b-4b", "Chemistry", "Activity 11B", "Q4b", "shared", "Anomalous results.", JOSH + "\n\nAnomalous results."),
    ("c-11b-4c", "Chemistry", "Activity 11B", "Q4c", "shared", "Anomalous results.", JOSH + "\n\nAnomalous results."),
    ("c-11b-5", "Chemistry", "Activity 11B", "Q5", "shared", None, JOSH),
    ("c-11b-5t", "Chemistry", "Activity 11B", "Q5", "text", "Describe the pattern in Josh’s results. Use numbers from the table.",
     "Describe the pattern in Josh’s results. Use numbers from his results."),
    ("c-11c-3", "Chemistry", "Activity 11C", "Q3", "text",
     "Plot a line graph of Josh’s mean results from Activity 11B on the grid. Label both axes with the variable and units, choose an even scale, plot crosses and draw a line of best fit.",
     "Josh timed paper helicopters falling 2 m. His mean times were: 4 cm wings 1.3 s, 6 cm wings 1.8 s, 8 cm wings 2.4 s, 10 cm wings 3.0 s and 12 cm wings 3.5 s. "
     "Plot a line graph of these results on the grid. Label both axes with the variable and units, choose an even scale, plot crosses and draw a line of best fit."),
    ("c-11a-2", "Chemistry", "Homework 11A", "Q2", "text", "Explain the difference between discrete and continuous data. Give one example of each that is not in Q1.",
     "Explain the difference between discrete and continuous data. Give one example of each of your own."),
    ("c-pt2-14", "Chemistry", "Practice Test 2", "Q14", "text", "In this investigation, name the independent variable, the dependent variable and one control variable.",
     "Priya and Tom held a nichrome wire at three different positions in a roaring Bunsen flame and timed how long it took to glow red at each one. "
     "In this investigation, name the independent variable, the dependent variable and one control variable."),
    ("c-pt5-21", "Chemistry", "Practice Test 5", "Q21", "text", "State the conclusion of the nichrome wire investigation and explain why the inner cone is cool.",
     "In the nichrome wire investigation, a wire was held at different positions in a roaring Bunsen flame and timed until it glowed red. "
     "State the conclusion of the investigation and explain why the inner blue cone is cool."),
    # version 36: found by sitting every test as a student. Q2 and Q10 talk about "the picture" (parts numbered 1 to 7) but only Q1 showed it;
    # three questions use the lens colours without saying which colour is which magnification.
    ("b-1b-2i", "Biology", "Activity 1B", "Q2", "images", None, "@Q1"),
    ("b-1b-10i", "Biology", "Activity 1B", "Q10", "images", None, "@Q1"),
    ("b-3a-5", "Biology", "Activity 3A", "Q5", "shared", None, LENSES3),
    ("b-3a-6", "Biology", "Activity 3A", "Q6", "shared", None, LENSES3),
    ("b-4b-7", "Biology", "Homework 4B", "Q7", "shared", None, LENSES3),
]


def apply(con):
    """Applies every correction not applied yet. Returns (applied, waiting) lists of ids. Safe to run at every start."""
    done = set(filter(None, ((con.execute("SELECT value FROM settings WHERE key = 'bank_fixes_done'").fetchone() or [""])[0] or "").split(",")))
    applied, waiting = [], []
    for fid, subj, code, qno, field, old, new in FIXES:
        if fid in done: continue
        r = con.execute("SELECT q.id, q.assessment_id, q." + field + " AS cur FROM questions q JOIN assessments x ON x.id = q.assessment_id JOIN subjects s ON s.id = x.subject_id "
                        "WHERE s.name = ? AND x.code = ? AND x.active = 1 AND x.generated = 0 AND q.qno = ? ORDER BY x.id DESC LIMIT 1", (subj, code, qno)).fetchone()
        if not r: continue                                                  # not in this portal yet (the bank loads at first sign-in): checked again at the next start
        cur = r["cur"] or ""
        value = new
        if new == "@Q1":
            q1 = con.execute("SELECT images, img_dims FROM questions WHERE assessment_id = ? AND qno = 'Q1'", (r["assessment_id"],)).fetchone()
            value = (q1["images"] if q1 else "") or ""
        if cur == value: done.add(fid); continue
        if (old is None and cur) or (old is not None and cur != old): done.add(fid); continue   # the parent changed it: theirs wins
        try:
            changes = {field: value}
            if field == "images" and new == "@Q1" and q1: changes["img_dims"] = q1["img_dims"]
            qversions.edit(con, r["id"], changes); applied.append(fid); done.add(fid)
        except qversions.InUse: waiting.append(fid)                          # in use: tried again at the next start
    con.execute("INSERT INTO settings(key, value) VALUES ('bank_fixes_done', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (",".join(sorted(done)),))
    return applied, waiting
