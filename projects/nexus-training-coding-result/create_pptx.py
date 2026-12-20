from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
import os

# Create a new presentation
prs = Presentation()

# Set slide dimensions (widescreen 16:9)
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)

# ============================================================
# SLIDE 1: Title Slide
# ============================================================
title_slide_layout = prs.slide_layouts[0]  # Title slide layout
slide1 = prs.slides.add_slide(title_slide_layout)

# Title
slide1.shapes.title.text = "Professional Presentation"
slide1.shapes.title.text_frame.paragraphs[0].font.size = Pt(44)
slide1.shapes.title.text_frame.paragraphs[0].font.bold = True
slide1.shapes.title.text_frame.paragraphs[0].font.color.rgb = RGBColor(0x1B, 0x3A, 0x5C)

# Subtitle
subtitle = slide1.placeholders[1]
subtitle.text = "Created with python-pptx | Automated PowerPoint Generation"
subtitle.text_frame.paragraphs[0].font.size = Pt(20)
subtitle.text_frame.paragraphs[0].font.color.rgb = RGBColor(0x4A, 0x6F, 0x8C)

# ============================================================
# SLIDE 2: Agenda / Table of Contents
# ============================================================
blank_layout = prs.slide_layouts[6]  # Blank layout
slide2 = prs.slides.add_slide(blank_layout)

# Add title box
title_box = slide2.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12), Inches(1))
tf = title_box.text_frame
tf.text = "Agenda"
tf.paragraphs[0].font.size = Pt(36)
tf.paragraphs[0].font.bold = True
tf.paragraphs[0].font.color.rgb = RGBColor(0x1B, 0x3A, 0x5C)

# Add agenda items
agenda_items = [
    "1. Introduction & Overview",
    "2. Key Features & Capabilities",
    "3. Technical Architecture",
    "4. Implementation Examples",
    "5. Best Practices",
    "6. Summary & Next Steps"
]

agenda_box = slide2.shapes.add_textbox(Inches(1), Inches(1.5), Inches(11), Inches(5))
tf = agenda_box.text_frame
tf.word_wrap = True

for i, item in enumerate(agenda_items):
    if i == 0:
        p = tf.paragraphs[0]
    else:
        p = tf.add_paragraph()
    p.text = item
    p.font.size = Pt(22)
    p.font.color.rgb = RGBColor(0x2C, 0x3E, 0x50)
    p.space_after = Pt(16)
    p.level = 0

# ============================================================
# SLIDE 3: Key Features (with bullet points)
# ============================================================
slide3 = prs.slides.add_slide(blank_layout)

# Title
title_box = slide3.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12), Inches(1))
tf = title_box.text_frame
tf.text = "Key Features & Capabilities"
tf.paragraphs[0].font.size = Pt(36)
tf.paragraphs[0].font.bold = True
tf.paragraphs[0].font.color.rgb = RGBColor(0x1B, 0x3A, 0x5C)

# Feature boxes - create 3 columns
features = [
    {"title": "Programmatic Control", "desc": "Create, modify, and manipulate PowerPoint files entirely through Python code. No manual intervention needed.", "icon": "🔧"},
    {"title": "Rich Formatting", "desc": "Full control over fonts, colors, alignment, bullet styles, paragraph spacing, and text effects.", "icon": "🎨"},
    {"title": "Charts & Tables", "desc": "Embed native PowerPoint charts (bar, line, pie) and tables with data binding capabilities.", "icon": "📊"},
    {"title": "Images & Media", "desc": "Insert images, shapes, SmartArt, and even video/audio placeholders programmatically.", "icon": "🖼️"},
    {"title": "Slide Masters", "desc": "Work with slide layouts, masters, and placeholders for consistent branding across slides.", "icon": "📐"},
    {"title": "Export & Share", "desc": "Generate .pptx files ready for PowerPoint, Google Slides, Keynote, or PDF export.", "icon": "📤"},
]

# Create feature cards in a 3x2 grid
for idx, feature in enumerate(features):
    col = idx % 3
    row = idx // 3
    x = Inches(0.5 + col * 4.1)
    y = Inches(1.5 + row * 2.8)
    
    # Card background shape
    card = slide3.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE, x, y, Inches(3.8), Inches(2.5)
    )
    card.fill.solid()
    card.fill.fore_color.rgb = RGBColor(0xF0, 0xF4, 0xF8)
    card.line.color.rgb = RGBColor(0xD0, 0xD8, 0xE0)
    card.line.width = Pt(1)
    
    # Icon + Title
    text_box = slide3.shapes.add_textbox(x + Inches(0.2), y + Inches(0.15), Inches(3.4), Inches(0.6))
    tf = text_box.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = f"{feature['icon']}  {feature['title']}"
    p.font.size = Pt(16)
    p.font.bold = True
    p.font.color.rgb = RGBColor(0x1B, 0x3A, 0x5C)
    
    # Description
    desc_box = slide3.shapes.add_textbox(x + Inches(0.2), y + Inches(0.8), Inches(3.4), Inches(1.5))
    tf = desc_box.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = feature['desc']
    p.font.size = Pt(12)
    p.font.color.rgb = RGBColor(0x4A, 0x5A, 0x6A)
    p.line_spacing = Pt(16)

# ============================================================
# SLIDE 4: Technical Architecture (with a simple diagram using shapes)
# ============================================================
slide4 = prs.slides.add_slide(blank_layout)

# Title
title_box = slide4.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12), Inches(1))
tf = title_box.text_frame
tf.text = "Technical Architecture"
tf.paragraphs[0].font.size = Pt(36)
tf.paragraphs[0].font.bold = True
tf.paragraphs[0].font.color.rgb = RGBColor(0x1B, 0x3A, 0x5C)

# Create a simple flow diagram with shapes
components = [
    {"name": "Python Script", "x": 0.5, "y": 1.8, "w": 2.5, "h": 1.2, "color": RGBColor(0x34, 0x98, 0xDB)},
    {"name": "python-pptx\nLibrary", "x": 3.5, "y": 1.8, "w": 2.5, "h": 1.2, "color": RGBColor(0x2E, 0xCC, 0x71)},
    {"name": "Presentation\nObject Model", "x": 6.5, "y": 1.8, "w": 2.5, "h": 1.2, "color": RGBColor(0xF3, 0x9C, 0x12)},
    {"name": ".pptx File\nOutput", "x": 9.5, "y": 1.8, "w": 2.5, "h": 1.2, "color": RGBColor(0xE7, 0x4C, 0x3C)},
]

for comp in components:
    shape = slide4.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE,
        Inches(comp["x"]), Inches(comp["y"]),
        Inches(comp["w"]), Inches(comp["h"])
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = comp["color"]
    shape.line.fill.background()
    
    tf = shape.text_frame
    tf.word_wrap = True
    tf.paragraphs[0].alignment = PP_ALIGN.CENTER
    tf.paragraphs[0].font.size = Pt(14)
    tf.paragraphs[0].font.bold = True
    tf.paragraphs[0].font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    tf.paragraphs[0].text = comp["name"]
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE

# Add arrows between components
for i in range(len(components) - 1):
    start_x = Inches(components[i]["x"] + components[i]["w"])
    start_y = Inches(components[i]["y"] + components[i]["h"] / 2)
    end_x = Inches(components[i+1]["x"])
    end_y = Inches(components[i+1]["y"] + components[i+1]["h"] / 2)
    
    # Use a connector line
    connector = slide4.shapes.add_connector(
        1,  # straight connector
        start_x, start_y, end_x, end_y
    )
    connector.line.color.rgb = RGBColor(0x95, 0xA5, 0xA6)
    connector.line.width = Pt(2)

# Add description below
info_box = slide4.shapes.add_textbox(Inches(0.5), Inches(3.5), Inches(12), Inches(3.5))
tf = info_box.text_frame
tf.word_wrap = True

info_lines = [
    "Architecture Overview:",
    "",
    "1. Python Script — Your application code that drives the presentation creation",
    "2. python-pptx Library — The core library providing the API for PowerPoint manipulation",
    "3. Presentation Object Model — In-memory representation of slides, shapes, text, and formatting",
    "4. .pptx File Output — Standards-compliant Office Open XML package ready for use",
    "",
    "Key Benefits:",
    "• No COM automation or Windows-only dependencies",
    "• Pure Python implementation — cross-platform (Linux, macOS, Windows)",
    "• Generates valid OOXML that opens in PowerPoint, Google Slides, LibreOffice, Keynote",
    "• Supports all modern PowerPoint features: charts, tables, SmartArt, media, animations"
]

for i, line in enumerate(info_lines):
    if i == 0:
        p = tf.paragraphs[0]
    else:
        p = tf.add_paragraph()
    p.text = line
    if line.endswith(":") and not line.startswith("•"):
        p.font.bold = True
        p.font.size = Pt(16)
        p.font.color.rgb = RGBColor(0x1B, 0x3A, 0x5C)
    elif line.startswith("•"):
        p.font.size = Pt(13)
        p.font.color.rgb = RGBColor(0x4A, 0x5A, 0x6A)
        p.space_before = Pt(4)
    else:
        p.font.size = Pt(13)
        p.font.color.rgb = RGBColor(0x4A, 0x5A, 0x6A)

# ============================================================
# SLIDE 5: Code Example
# ============================================================
slide5 = prs.slides.add_slide(blank_layout)

# Title
title_box = slide5.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12), Inches(1))
tf = title_box.text_frame
tf.text = "Implementation Example"
tf.paragraphs[0].font.size = Pt(36)
tf.paragraphs[0].font.bold = True
tf.paragraphs[0].font.color.rgb = RGBColor(0x1B, 0x3A, 0x5C)

# Code block background
code_bg = slide5.shapes.add_shape(
    MSO_SHAPE.ROUNDED_RECTANGLE,
    Inches(0.5), Inches(1.3), Inches(12.3), Inches(5.5)
)
code_bg.fill.solid()
code_bg.fill.fore_color.rgb = RGBColor(0x1E, 0x1E, 0x2E)
code_bg.line.fill.background()

# Code text
code_text = '''from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor

# Create presentation
prs = Presentation()

# Add title slide
slide = prs.slides.add_slide(prs.slide_layouts[0])
slide.shapes.title.text = "Hello, PowerPoint!"
slide.placeholders[1].text = "Generated with python-pptx"

# Add content slide with bullet points
slide = prs.slides.add_slide(prs.slide_layouts[1])
slide.shapes.title.text = "Key Points"
body = slide.placeholders[1].text_frame
body.text = "First bullet point"
body.add_paragraph().text = "Second bullet point"
body.add_paragraph().text = "Third bullet point"

# Save
prs.save("output.pptx")'''

code_box = slide5.shapes.add_textbox(Inches(0.8), Inches(1.5), Inches(11.7), Inches(5.1))
tf = code_box.text_frame
tf.word_wrap = True

# Syntax highlighting simulation with colors
lines = code_text.split('\n')
for i, line in enumerate(lines):
    if i == 0:
        p = tf.paragraphs[0]
    else:
        p = tf.add_paragraph()
    p.text = line
    p.font.size = Pt(11)
    p.font.name = 'Consolas'
    p.space_after = Pt(2)
    p.space_before = Pt(0)
    
    # Simple syntax highlighting
    stripped = line.strip()
    if stripped.startswith('from') or stripped.startswith('import'):
        p.font.color.rgb = RGBColor(0xC7, 0x92, 0xEA)  # Purple for imports
    elif stripped.startswith('#'):
        p.font.color.rgb = RGBColor(0x6A, 0x99, 0x55)  # Green for comments
    elif '=' in stripped and not stripped.startswith(' '):
        p.font.color.rgb = RGBColor(0xFF, 0xCB, 0x6B)  # Yellow for assignments
    elif stripped.startswith('prs.') or stripped.startswith('slide.') or stripped.startswith('body.'):
        p.font.color.rgb = RGBColor(0x82, 0xAA, 0xFF)  # Blue for method calls
    else:
        p.font.color.rgb = RGBColor(0xD4, 0xD4, 0xD4)  # Default gray

# ============================================================
# SLIDE 6: Best Practices
# ============================================================
slide6 = prs.slides.add_slide(blank_layout)

# Title
title_box = slide6.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12), Inches(1))
tf = title_box.text_frame
tf.text = "Best Practices"
tf.paragraphs[0].font.size = Pt(36)
tf.paragraphs[0].font.bold = True
tf.paragraphs[0].font.color.rgb = RGBColor(0x1B, 0x3A, 0x5C)

# Two-column layout
left_items = [
    ("Use Slide Layouts", "Leverage built-in layouts (title, title+content, section header) for consistency and easier maintenance."),
    ("Reuse Slide Masters", "Define branding, fonts, colors in slide master; avoid hardcoding styles on every slide."),
    ("Batch Operations", "Create slides in loops; build content programmatically from data structures (JSON, CSV, DB)."),
    ("Handle Text Encoding", "Use UTF-8; python-pptx handles Unicode natively for international content."),
]

right_items = [
    ("Optimize Images", "Compress images before inserting; use appropriate formats (PNG for graphics, JPEG for photos)."),
    ("Validate Output", "Open generated .pptx in PowerPoint to verify rendering; test on target platforms."),
    ("Version Control", "Track template .pptx files in Git; regenerate presentations from code on changes."),
    ("Error Handling", "Wrap in try/except; validate slide indices, placeholder names, and file permissions."),
]

# Left column
left_box = slide6.shapes.add_textbox(Inches(0.5), Inches(1.3), Inches(5.8), Inches(5.5))
tf = left_box.text_frame
tf.word_wrap = True

for i, (title, desc) in enumerate(left_items):
    if i == 0:
        p = tf.paragraphs[0]
    else:
        p = tf.add_paragraph()
        p.space_before = Pt(16)
    p.text = f"✓  {title}"
    p.font.size = Pt(16)
    p.font.bold = True
    p.font.color.rgb = RGBColor(0x27, 0xAE, 0x60)
    
    p2 = tf.add_paragraph()
    p2.text = desc
    p2.font.size = Pt(12)
    p2.font.color.rgb = RGBColor(0x4A, 0x5A, 0x6A)
    p2.line_spacing = Pt(16)

# Right column
right_box = slide6.shapes.add_textbox(Inches(7), Inches(1.3), Inches(5.8), Inches(5.5))
tf = right_box.text_frame
tf.word_wrap = True

for i, (title, desc) in enumerate(right_items):
    if i == 0:
        p = tf.paragraphs[0]
    else:
        p = tf.add_paragraph()
        p.space_before = Pt(16)
    p.text = f"✓  {title}"
    p.font.size = Pt(16)
    p.font.bold = True
    p.font.color.rgb = RGBColor(0x27, 0xAE, 0x60)
    
    p2 = tf.add_paragraph()
    p2.text = desc
    p2.font.size = Pt(12)
    p2.font.color.rgb = RGBColor(0x4A, 0x5A, 0x6A)
    p2.line_spacing = Pt(16)

# ============================================================
# SLIDE 7: Summary / Thank You
# ============================================================
slide7 = prs.slides.add_slide(blank_layout)

# Large centered title
title_box = slide7.shapes.add_textbox(Inches(1), Inches(2), Inches(11), Inches(1.5))
tf = title_box.text_frame
tf.word_wrap = True
tf.paragraphs[0].alignment = PP_ALIGN.CENTER
p = tf.paragraphs[0]
p.text = "Thank You!"
p.font.size = Pt(54)
p.font.bold = True
p.font.color.rgb = RGBColor(0x1B, 0x3A, 0x5C)

# Subtitle
sub_box = slide7.shapes.add_textbox(Inches(1), Inches(3.5), Inches(11), Inches(1))
tf = sub_box.text_frame
tf.word_wrap = True
tf.paragraphs[0].alignment = PP_ALIGN.CENTER
p = tf.paragraphs[0]
p.text = "Questions & Discussion"
p.font.size = Pt(24)
p.font.color.rgb = RGBColor(0x4A, 0x6F, 0x8C)

# Footer info
footer_box = slide7.shapes.add_textbox(Inches(1), Inches(5), Inches(11), Inches(1))
tf = footer_box.text_frame
tf.word_wrap = True
tf.paragraphs[0].alignment = PP_ALIGN.CENTER
p = tf.paragraphs[0]
p.text = "Generated with python-pptx | github.com/scanny/python-pptx"
p.font.size = Pt(14)
p.font.color.rgb = RGBColor(0x95, 0xA5, 0xA6)

# ============================================================
# SAVE
# ============================================================
output_path = r"C:\Users\ashut\Nexus\projects\nexus-training-coding-result\Professional_Presentation.pptx"
prs.save(output_path)
print(f"Presentation saved to: {os.path.abspath(output_path)}")
print(f"Total slides: {len(prs.slides)}")