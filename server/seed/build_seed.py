"""Builds content.json and the practice sheet. Needs `pip install reportlab`.

Run it only after changing the starter lessons: python seed/build_seed.py
"""
import json
from pathlib import Path

HERE = Path(__file__).parent


def lesson(id, title, subject, topic, level, description, body, requires=(), attachments=()):
    return dict(id=id, kind="lesson", title=title, subject=subject, topic=topic, level=level, description=description,
                requires=list(requires), attachments=list(attachments), content={"body": body.strip()})


def quiz(id, title, of, *questions):
    qs = [{"id": f"q{n}", "explain": explain, "type": type, "prompt": prompt, "answer": answer, **({"options": options} if options else {})}
          for n, (type, prompt, options, answer, explain) in enumerate(questions, 1)]
    return dict(id=id, kind="quiz", title=title, subject=of["subject"], topic=of["topic"], level=of["level"],
                description=f"{len(qs)} questions on “{of['title']}”.", lesson_id=of["id"], content={"questions": qs})


def file(id, kind, title, subject, topic, level, description, name):
    return dict(id=id, kind=kind, title=title, subject=subject, topic=topic, level=level, description=description, file=name)


fractions = lesson("equal-fractions", "Fractions that are equal", "Maths", "Fractions", 1,
    "Why 1/2 and 2/4 are the same amount, and how to simplify.", """
A fraction describes part of a whole. In **3/4**, the bottom number says the whole is cut into 4 equal parts. The top number says we have 3 of them.

![Three bars of the same length, cut into 2, 4 and 8 parts, each with half shaded](res:fraction-bars)

## The same amount, cut differently

Look at the bars. One half, two quarters and four eighths all cover the same length. We call these **equivalent fractions**.

To make an equivalent fraction, multiply the top and the bottom by the same number:

- 1/2 → multiply both by 2 → 2/4
- 1/2 → multiply both by 4 → 4/8

You have not changed the amount. You have only cut it into smaller pieces.

## Making a fraction simpler

Go the other way by dividing the top and bottom by the same number. To simplify **6/9**, notice that 3 divides into both:

- 6 ÷ 3 = 2
- 9 ÷ 3 = 3

So 6/9 = **2/3**. Nothing bigger than 1 divides into both 2 and 3, so this is the simplest form.

> **Try it.** Fold a sheet of paper in half and shade one side. Now fold it in half again and open it. How many quarters are shaded?
""", attachments=["fraction-bars"])

adding = lesson("adding-fractions", "Adding fractions", "Maths", "Fractions", 2,
    "Add fractions by first cutting them into pieces of the same size.", """
You can only add pieces that are the **same size**.

## Same bottom number

If the bottom numbers match, add the tops and keep the bottom.

**1/5 + 3/5 = 4/5**

One fifth and three fifths make four fifths. The pieces are still fifths, so the bottom does not change.

## Different bottom numbers

For **1/2 + 1/3**, halves and thirds are different sizes. Find a number that both 2 and 3 divide into. The smallest is 6.

1. 1/2 = 3/6
2. 1/3 = 2/6
3. 3/6 + 2/6 = **5/6**

## A common mistake

Do not add the bottoms. 1/2 + 1/2 is **not** 2/4. Two halves make one whole, and 2/4 is only a half.

> **Try it.** Meena walks 1/4 of the way to school, rests, then walks another 1/2. How much of the way has she walked? Turn 1/2 into quarters first.
""", requires=["equal-fractions"], attachments=["fractions-practice"])

percent = lesson("percentages", "Percentages in the market", "Maths", "Percentages", 3,
    "Use percentages to work out discounts and compare prices.", """
**Per cent** means *out of every hundred*. 25% is 25 out of 100, which is 25/100, or 1/4.

## Useful ones to remember

| Percentage | Fraction | Quick method |
|---|---|---|
| 50% | 1/2 | divide by 2 |
| 25% | 1/4 | divide by 4 |
| 10% | 1/10 | divide by 10 |
| 1% | 1/100 | divide by 100 |

## Building others

Find **30% of 240** by starting with 10%.

- 10% of 240 = 24
- 30% is three of those: 3 × 24 = **72**

## Discounts

A 400-rupee bag has 15% off.

1. 10% of 400 = 40
2. 5% is half of that = 20
3. 15% = 40 + 20 = 60
4. New price = 400 − 60 = **340 rupees**

> **Try it.** One shop takes 20% off a 500-rupee shirt. Another takes 90 rupees off. Which shop is cheaper?
""", requires=["adding-fractions"])

water = lesson("water-cycle", "The water cycle", "Science", "Water", 1,
    "Follow a drop of water from the sea to the sky and back.", """
The water in your cup is very old. The same water has been moving between sea, sky and land for billions of years. This journey is called the **water cycle**.

![The sun heats the sea, water vapour rises, clouds form, rain falls on hills and a river runs back to the sea](res:water-cycle-picture)

## Four steps

1. **Evaporation.** The sun warms seas, lakes and rivers. Some of the water turns into a gas called *water vapour* and rises.
2. **Condensation.** High up, the air is cold. The vapour turns back into tiny drops, which gather as clouds.
3. **Precipitation.** The drops join and grow heavy. They fall as rain, snow or hail.
4. **Collection.** Water runs into rivers, soaks into the ground to fill wells, and returns to the sea.

Plants help too. They take in water through their roots and release vapour from their leaves. This is called **transpiration**.

## See it yourself

Put a little water in a clear bottle, close it, and leave it in the sun. After a few hours, look at the inside near the top. The drops there evaporated from below and condensed again.
""", attachments=["water-cycle-picture"])

plants = lesson("photosynthesis", "How plants make food", "Science", "Plants", 2,
    "What leaves need, what they make, and why we depend on them.", """
Animals eat food. Plants **make** it. The process is called **photosynthesis**, and it happens mostly in the leaves.

![A leaf taking in sunlight, water and carbon dioxide, and giving out oxygen and sugar](res:leaf-picture)

## What goes in

- **Sunlight**, caught by a green substance called *chlorophyll*
- **Water**, carried up from the roots
- **Carbon dioxide**, a gas that enters through tiny holes in the leaf called *stomata*

## What comes out

- **Sugar** (glucose), which the plant uses to live and grow
- **Oxygen**, which is released into the air

carbon dioxide + water + light → sugar + oxygen

## Why it matters

Almost every meal begins with photosynthesis. Rice stores the sugar as starch. A goat eats leaves, and we drink its milk. The oxygen we breathe also comes from plants and from tiny living things in the sea.

> **Try it.** Cover part of a leaf with dark paper for a few days, leaving it on the plant. Then compare the covered part with the rest.
""", requires=["water-cycle"], attachments=["leaf-picture"])

safe = lesson("safe-water", "Making water safe to drink", "Health", "Safe water", 1,
    "Clear water can still carry germs. Learn how to treat and store it.", """
Water can look perfectly clear and still carry germs that cause diarrhoea, cholera and typhoid. You cannot see, smell or taste most of them.

## Boil it

1. If the water is cloudy, let it settle and pour it through a clean cloth first.
2. Heat it to a **rolling boil**, with large bubbles that keep coming when you stir.
3. Keep it boiling for **1 minute**. In places higher than 2,000 metres, boil for 3 minutes.
4. Let it cool with the lid on.

A cloth removes dirt, but **not** germs. Filtering through cloth is only the first step.

## Keep it safe

Clean water can become unsafe again. Store it in a clean container with a lid. Pour the water out or use a tap or a long-handled ladle, so that hands and cups never touch it.

## Wash your hands

Use soap for about 20 seconds after using the toilet and before you eat or cook.

> **Boiling does not remove chemicals.** If a well is marked unsafe because of arsenic, fluoride or pesticides, do not drink from it, even after boiling.
""")

ITEMS = [
    file("fraction-bars", "image", "Fraction bars", "Maths", "Fractions", 1, "One half, two quarters and four eighths.", "fraction-bars.svg"),
    file("water-cycle-picture", "image", "Water cycle diagram", "Science", "Water", 1, "The four steps of the water cycle.", "water-cycle.svg"),
    file("leaf-picture", "image", "Photosynthesis diagram", "Science", "Plants", 2, "What a leaf takes in and gives out.", "leaf.svg"),
    file("fractions-practice", "pdf", "Fractions practice sheet", "Maths", "Fractions", 2, "Twelve problems with answers on page 2.", "fractions-practice.pdf"),
    fractions, adding, percent, water, plants, safe,
    quiz("equal-fractions-quiz", "Quiz: equal fractions", fractions,
         ("single", "Which fraction is equal to 1/2?", ["2/3", "4/8", "3/5", "1/4"], 1, "Multiply the top and bottom of 1/2 by 4 to get 4/8."),
         ("number", "Fill in the missing number: 2/3 = ?/12", None, 8, "3 × 4 = 12, so multiply the top by 4 too: 2 × 4 = 8."),
         ("single", "What is 10/15 in its simplest form?", ["5/10", "1/5", "2/3", "10/15"], 2, "5 divides into both: 10 ÷ 5 = 2 and 15 ÷ 5 = 3."),
         ("multi", "Choose every fraction equal to 3/4.", ["6/8", "4/5", "9/12", "3/8"], [0, 2], "6/8 is 3/4 with both parts doubled. 9/12 is 3/4 with both parts multiplied by 3."),
         ("single", "Ravi eats 2/8 of a roti. Asha eats 1/4 of one the same size. Who ate more?", ["Ravi", "Asha", "They ate the same"], 2, "2/8 simplifies to 1/4.")),
    quiz("adding-fractions-quiz", "Quiz: adding fractions", adding,
         ("single", "2/7 + 3/7 = ?", ["5/14", "5/7", "6/7", "1/7"], 1, "The pieces are the same size, so add the tops and keep the 7."),
         ("number", "1/2 + 1/4 = ? Write a fraction or a decimal.", None, 0.75, "1/2 = 2/4, and 2/4 + 1/4 = 3/4."),
         ("single", "What do you do first to work out 1/3 + 1/4?", ["Add 3 and 4", "Turn both into twelfths", "Add the tops", "Turn both into sevenths"], 1, "12 is the smallest number that 3 and 4 both divide into."),
         ("number", "1/3 + 1/6 = ? Write a fraction.", None, 0.5, "1/3 = 2/6, and 2/6 + 1/6 = 3/6 = 1/2."),
         ("single", "Why is 1/2 + 1/2 = 2/4 wrong?", ["2/4 is only a half, but two halves make a whole", "You should subtract", "Halves cannot be added"], 0, "The bottom number stays the same: 2/2 = 1.")),
    quiz("percentages-quiz", "Quiz: percentages", percent,
         ("number", "What is 10% of 350?", None, 35, "Divide by 10."),
         ("single", "25% is the same as…", ["1/25", "1/4", "2/5", "1/5"], 1, "25/100 simplifies to 1/4."),
         ("number", "What is 30% of 80?", None, 24, "10% is 8, and 3 × 8 = 24."),
         ("number", "A 600-rupee radio has 20% off. What is the new price in rupees?", None, 480, "20% of 600 is 120, and 600 − 120 = 480."),
         ("single", "Which is the largest?", ["1/2", "45%", "3/5", "0.55"], 2, "3/5 = 60%, which is more than 55%, 50% and 45%.")),
    quiz("water-cycle-quiz", "Quiz: the water cycle", water,
         ("single", "What makes water evaporate from the sea?", ["The moon", "Heat from the sun", "Fish", "Salt"], 1, "The sun's heat turns some of the water into vapour."),
         ("text", "What is the name for water vapour turning back into drops?", None, ["condensation", "condensing"], "Condensation happens when the vapour cools."),
         ("multi", "Which of these are precipitation?", ["Rain", "Snow", "Wind", "Hail"], [0, 1, 3], "Precipitation is water falling from clouds, liquid or frozen."),
         ("single", "Where does well water come from?", ["Water that soaked into the ground", "It is made by rock", "Only from the sea"], 0, "Rain soaks into the ground and collects there."),
         ("single", "Plants release water vapour from their leaves. This is called…", ["collection", "transpiration", "hail"], 1, "Transpiration adds water vapour to the air.")),
    quiz("photosynthesis-quiz", "Quiz: how plants make food", plants,
         ("multi", "What does a plant need for photosynthesis?", ["Sunlight", "Carbon dioxide", "Water", "Sugar"], [0, 1, 2], "Sugar is what the plant makes, not what it needs."),
         ("single", "Which gas do plants release during photosynthesis?", ["Carbon dioxide", "Oxygen", "Nitrogen"], 1, "Oxygen is released through the stomata."),
         ("text", "What is the green substance that catches sunlight?", None, ["chlorophyll", "chlorophyl"], "Chlorophyll also gives leaves their colour."),
         ("single", "Where does carbon dioxide enter the leaf?", ["Through the roots", "Through the stomata", "Through the stem"], 1, "Stomata are tiny holes, mostly on the underside of the leaf."),
         ("single", "Why does a plant kept in the dark stop growing well?", ["It gets too cold", "It cannot make sugar", "It has too much oxygen"], 1, "Without light there is no photosynthesis, so no new food.")),
    quiz("safe-water-quiz", "Quiz: safe water", safe,
         ("single", "The water from a pond looks clear. Is it safe to drink?", ["Yes, clear water is clean", "Not without treating it", "Only in the morning"], 1, "Germs are too small to see."),
         ("number", "At low altitude, for how many minutes should water keep a rolling boil?", None, 1, "One minute, or three minutes above 2,000 metres."),
         ("single", "What does pouring water through a cloth do?", ["Kills all germs", "Removes some dirt", "Removes chemicals"], 1, "You still need to boil it."),
         ("multi", "Which habits keep stored water safe?", ["A lid on the container", "Dipping cups in by hand", "Using a tap or ladle"], [0, 2], "Hands and cups can carry germs into clean water."),
         ("single", "A well is marked unsafe because of arsenic. What should you do?", ["Boil the water longer", "Use a different source", "Filter it through cloth"], 1, "Boiling does not remove chemicals such as arsenic.")),
]

SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" font-family="sans-serif" font-size="17">{body}</svg>\n'


def pictures():
    bars = '<rect width="640" height="250" fill="#fff"/>'
    for row, (parts, label) in enumerate(((2, "1/2"), (4, "2/4"), (8, "4/8"))):
        y, w = 24 + row * 74, 520 / parts
        bars += f'<text x="22" y="{y + 32}" fill="#1b2340" font-weight="bold">{label}</text>'
        bars += "".join(f'<rect x="{90 + i * w:g}" y="{y}" width="{w:g}" height="50" fill="{"#f5a800" if i < parts / 2 else "#eef1f8"}" stroke="#1b2340" stroke-width="2"/>' for i in range(parts))
    (HERE / "fraction-bars.svg").write_text(SVG.format(w=640, h=250, body=bars), "utf-8")

    t = lambda x, y, s, c="#1b2340": f'<text x="{x}" y="{y}" fill="{c}" text-anchor="middle" font-weight="bold">{s}</text>'
    arrow = '<defs><marker id="a" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0 0L10 5L0 10z" fill="#1b2340"/></marker></defs>'
    line = lambda d: f'<path d="{d}" fill="none" stroke="#1b2340" stroke-width="3" marker-end="url(#a)"/>'
    cloud = lambda x, y: f'<g fill="#fff" stroke="#7c8bb0" stroke-width="2"><path d="M{x} {y}a28 28 0 0 1 6-55a40 40 0 0 1 76-8a32 32 0 0 1 22 63z"/></g>'
    water_svg = arrow + '<rect width="640" height="400" fill="#dcebfb"/><circle cx="80" cy="70" r="36" fill="#f5a800"/>' \
        '<path d="M330 400L640 400L640 190L560 150L470 235L400 290z" fill="#6fa86a"/><path d="M0 310H350L420 400H0z" fill="#2f7fd1"/>' \
        '<path d="M545 195Q500 260 450 285T345 330" fill="none" stroke="#2f7fd1" stroke-width="12"/>' + cloud(250, 120) + cloud(470, 122) + \
        "".join(f'<path d="M{x} 132l-5 18" stroke="#2f7fd1" stroke-width="4"/>' for x in range(490, 580, 20)) + \
        line("M150 300V170") + line("M200 300V170") + line("M365 85H435") + \
        t(78, 235, "1 Evaporation") + t(302, 160, "2 Condensation") + t(545, 24, "3 Precipitation") + t(180, 360, "4 Collection", "#fff")
    (HERE / "water-cycle.svg").write_text(SVG.format(w=640, h=400, body=water_svg), "utf-8")

    leaf = arrow + '<rect width="640" height="380" fill="#fff"/><circle cx="80" cy="65" r="34" fill="#f5a800"/>' \
        '<path d="M190 220C230 90 400 70 480 150C440 280 290 310 190 220z" fill="#5a9e4b" stroke="#2f6b2a" stroke-width="3"/>' \
        '<path d="M150 260Q300 190 480 150M280 205L300 140M340 185L365 125M300 198L345 250M370 176L410 215" fill="none" stroke="#2f6b2a" stroke-width="4"/>' + \
        line("M115 90L235 150") + line("M120 340L160 268") + line("M600 330L440 235") + line("M430 120L530 60") + line("M300 285V325") + \
        t(80, 125, "Sunlight") + t(120, 365, "Water") + t(545, 360, "Carbon dioxide") + t(565, 48, "Oxygen") + t(300, 350, "Sugar")
    (HERE / "leaf.svg").write_text(SVG.format(w=640, h=380, body=leaf), "utf-8")


def practice_sheet():
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen.canvas import Canvas
    problems = [("Simplify 4/8", "1/2"), ("Simplify 9/12", "3/4"), ("Simplify 10/25", "2/5"), ("2/5 = ?/20", "8"),
                ("1/6 + 4/6", "5/6"), ("3/8 + 1/8", "1/2"), ("1/2 + 1/3", "5/6"), ("1/4 + 1/2", "3/4"),
                ("2/3 + 1/6", "5/6"), ("1/5 + 1/2", "7/10"), ("3/4 + 1/8", "7/8"),
                ("A tank is 1/3 full. Rain adds another 1/4. How full is it?", "7/12")]
    c = Canvas(str(HERE / "fractions-practice.pdf"), pagesize=A4, invariant=1)
    c.setTitle("Fractions practice sheet")
    for title, answers in (("Fractions practice", False), ("Answers", True)):
        c.setFont("Helvetica-Bold", 24)
        c.drawString(60, 770, title)
        c.setFont("Helvetica", 14)
        if not answers:
            c.drawString(60, 745, "Work in your notebook. Give every answer in its simplest form.")
        for n, (q, a) in enumerate(problems, 1):
            c.drawString(60, 745 - 45 * n, f"{n}.  {q}" + (f"   =   {a}" if answers else ""))
        c.showPage()
    c.save()


if __name__ == "__main__":
    pictures()
    practice_sheet()
    (HERE / "content.json").write_text(json.dumps(ITEMS, ensure_ascii=False, indent=1) + "\n", "utf-8")
