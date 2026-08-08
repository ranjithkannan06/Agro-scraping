"""
Script to generate an exhaustive, beautifully styled .docx guide explaining the 
entire file structure, functionalities, Docker containerization, and data architecture 
for the Agro-Scraping / Farmer's Hub project.
"""
import os
import docx
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

def set_cell_background(cell, fill_hex):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    tcPr.append(shd)

def set_cell_margins(cell, top=100, bottom=100, left=150, right=150):
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement('w:tcMar')
    for m, val in [('top', top), ('bottom', bottom), ('left', left), ('right', right)]:
        node = OxmlElement(f'w:{m}')
        node.set(qn('w:w'), str(val))
        node.set(qn('w:type'), 'dxa')
        tcMar.append(node)
    tcPr.append(tcMar)

def add_heading_styled(doc, text, level):
    p = doc.add_heading(level=level)
    run = p.add_run(text)
    p.paragraph_format.space_before = Pt(14)
    p.paragraph_format.space_after = Pt(6)
    if level == 1:
        run.font.size = Pt(20)
        run.font.bold = True
        run.font.color.rgb = RGBColor(16, 114, 76)  # Emerald green
    elif level == 2:
        run.font.size = Pt(15)
        run.font.bold = True
        run.font.color.rgb = RGBColor(30, 41, 59)   # Slate 800
    elif level == 3:
        run.font.size = Pt(12)
        run.font.bold = True
        run.font.color.rgb = RGBColor(51, 65, 85)   # Slate 700
    return p

def add_callout(doc, text, title="IMPORTANT"):
    table = doc.add_table(rows=1, cols=1)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = table.cell(0, 0)
    cell.width = Inches(6.5)
    set_cell_background(cell, "F0FDF4")  # Light emerald tint
    set_cell_margins(cell, top=140, bottom=140, left=200, right=200)
    
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(4)
    r_title = p.add_run(f"[{title}] ")
    r_title.bold = True
    r_title.font.color.rgb = RGBColor(16, 114, 76)
    r_text = p.add_run(text)
    r_text.font.color.rgb = RGBColor(30, 41, 59)
    doc.add_paragraph().paragraph_format.space_after = Pt(6)

def add_code_block(doc, code_text):
    table = doc.add_table(rows=1, cols=1)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = table.cell(0, 0)
    cell.width = Inches(6.5)
    set_cell_background(cell, "F8FAFC")  # Light slate tint
    set_cell_margins(cell, top=120, bottom=120, left=180, right=180)
    
    p = cell.paragraphs[0]
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(2)
    r = p.add_run(code_text)
    r.font.name = "Consolas"
    r.font.size = Pt(9.5)
    r.font.color.rgb = RGBColor(15, 23, 42)
    doc.add_paragraph().paragraph_format.space_after = Pt(6)

def build_docx():
    doc = docx.Document()

    # Set Margins
    sections = doc.sections
    for section in sections:
        section.top_margin = Inches(0.8)
        section.bottom_margin = Inches(0.8)
        section.left_margin = Inches(0.8)
        section.right_margin = Inches(0.8)

    # Document Title
    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_title = p_title.add_run("Farmer's Hub (Agro-Scraping)\nSystem Architecture & Codebase Teaching Guide")
    r_title.font.size = Pt(24)
    r_title.font.bold = True
    r_title.font.color.rgb = RGBColor(16, 114, 76)
    p_title.paragraph_format.space_after = Pt(4)

    p_sub = doc.add_paragraph()
    p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_sub = p_sub.add_run("Complete File Structure, Functionalities, Docker Architecture, & Data Flow Analysis")
    r_sub.font.size = Pt(12)
    r_sub.font.italic = True
    r_sub.font.color.rgb = RGBColor(100, 116, 139)
    p_sub.paragraph_format.space_after = Pt(20)

    # Section 1: Executive Overview
    add_heading_styled(doc, "1. Executive System Overview", level=1)
    p = doc.add_paragraph(
        "Farmer's Hub (Agro-Scraping) is an automated end-to-end agricultural mandi price aggregation platform. "
        "The application automatically extracts live wholesale market rates from government & agricultural web portals, "
        "processes and normalizes raw scraped data into a clean administrative hierarchy, stores records in a dual database layer "
        "(MongoDB + Google Sheets), and serves live market rates to farmers via a high-performance web dashboard."
    )
    p.paragraph_format.space_after = Pt(8)

    add_callout(doc, "Dual Deployment Mode: The platform runs both locally via Docker (Nginx + FastAPI + MongoDB + Playwright Scraper) and on Vercel Serverless Production (Google Sheets API Bridge for zero-cost cloud hosting).", "KEY CONCEPT")

    # Section 2: End-to-End System Architecture
    add_heading_styled(doc, "2. End-to-End Architecture & Data Flow", level=1)
    doc.add_paragraph(
        "The system operates in four synchronized layers:"
    ).paragraph_format.space_after = Pt(4)

    flow_steps = [
        ("Layer 1: Web Scraper Engine (Playwright + Python)", "Performs dynamic web scraping on agricultural portals (e.g. Vayal Agro), navigating landing pages, triggering AJAX city loading, and extracting structured commodity prices (Min, Max, Modal rates, Unit)."),
        ("Layer 2: Dual Storage & ETL Pipeline", "Extracted records pass through the transformer where District, Market, Category, and Date fields are normalized. Cleaned records are concurrently upserted to MongoDB (local storage) and synced to Google Sheets via single-request batch updates."),
        ("Layer 3: Backend API Bridge Layer", "Local environment uses FastAPI (Uvicorn) with MongoDB driver (Motor/PyMongo). Vercel Cloud uses Serverless Python functions (gspread + Google Service Account) to read directly from Google Sheets without needing a cloud database."),
        ("Layer 4: HTML5 Frontend Dashboard", "Interactive glassmorphism web dashboard featuring Chart.js historical trend visualizations, language toggling (English/Tamil), search filters, and WebSocket real-time notification push.")
    ]

    for title, desc in flow_steps:
        p_step = doc.add_paragraph()
        p_step.paragraph_format.left_indent = Inches(0.25)
        p_step.paragraph_format.space_after = Pt(4)
        r_b = p_step.add_run(f"• {title}: ")
        r_b.bold = True
        r_b.font.color.rgb = RGBColor(16, 114, 76)
        p_step.add_run(desc)

    # Section 3: Comprehensive Folder & File Structure
    add_heading_styled(doc, "3. Exhaustive Folder & File Directory Breakdown", level=1)
    doc.add_paragraph(
        "Below is the complete project directory layout and the detailed responsibility of every file and folder in the repository:"
    ).paragraph_format.space_after = Pt(8)

    # Table for Directory Overview
    table_dir = doc.add_table(rows=1, cols=3)
    table_dir.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr_cells = table_dir.rows[0].cells
    hdr_cells[0].text = "Directory / File"
    hdr_cells[1].text = "Core Function / Responsibility"
    hdr_cells[2].text = "Key Components"
    
    for cell in hdr_cells:
        set_cell_background(cell, "10724E")
        set_cell_margins(cell, top=100, bottom=100, left=120, right=120)
        for p in cell.paragraphs:
            for r in p.runs:
                r.font.bold = True
                r.font.color.rgb = RGBColor(255, 255, 255)

    dir_data = [
        ("api/", "Vercel Serverless Function Bridge", "index.py, requirements.txt"),
        ("backend/", "Local FastAPI REST API Server", "src/main.py, src/api/routes.py, Dockerfile"),
        ("scraper/", "Automated Playwright Web Scraper", "src/main.py, vayal_scraper.py, extractor.py, google_sheets.py"),
        ("web_dashboard/", "Frontend HTML5/JS Web Application", "index.html, Chart.js, Tailwind CSS"),
        ("nginx/", "Nginx Reverse Proxy Configuration", "nginx.conf"),
        ("diagnostics/", "System Health & Test Scripts", "check_mongodb.py, check_sheets.py, test_e2e.py"),
        ("scratch/", "Data Normalization & Utility Scripts", "normalize_all_data.py"),
        (".agents/", "Agent Skills & System Guidelines", "skills/web-scraper, skills/frontend-developer"),
        ("docker-compose.yml", "Multi-container Docker Orchestration", "Services: backend, mongo, nginx, scraper"),
        (".env", "Environment Secrets & API Credentials", "MONGODB_URL, GOOGLE_SHEET_ID, JWT_SECRET"),
    ]

    for row_idx, (d, desc, comp) in enumerate(dir_data):
        row_cells = table_dir.add_row().cells
        bg_color = "F8FAFC" if row_idx % 2 == 0 else "FFFFFF"
        for i, text in enumerate([d, desc, comp]):
            cell = row_cells[i]
            cell.text = text
            set_cell_background(cell, bg_color)
            set_cell_margins(cell, top=80, bottom=80, left=100, right=100)
            if i == 0:
                cell.paragraphs[0].runs[0].font.bold = True
                cell.paragraphs[0].runs[0].font.name = "Consolas"

    doc.add_paragraph().paragraph_format.space_after = Pt(10)

    # Detailed Subdirectory Breakdown
    add_heading_styled(doc, "3.1 Module-by-Module Deep Dive", level=2)

    modules = [
        ("A. api/ (Vercel Serverless Function Bridge)", [
            ("api/index.py", "Acts as the single Vercel serverless entrypoint. Implements custom BaseHTTPRequestHandler routing for /api/prices, /api/prices/latest, /api/districts, /api/districts/stats, /api/markets, /api/categories. Connects directly to Google Sheets using gspread and google.oauth2.service_account credentials. Features an in-process 5-minute TTL cache (_cache) to ensure superfast responses (<50ms) without exceeding Google API quotas."),
            ("api/requirements.txt", "Minimal dependencies required for Vercel cloud runtime: gspread, google-auth.")
        ]),
        ("B. backend/ (Local FastAPI REST Engine)", [
            ("backend/src/main.py", "Application startup file initializing FastAPI, setting up CORS middleware, mounting static web dashboard files, establishing MongoDB connection lifespan, and starting Uvicorn server on port 8000."),
            ("backend/src/api/routes.py", "Defines REST endpoints for local deployment: GET /api/prices (paginated & filtered), GET /api/prices/latest (latest price per commodity), GET /api/districts (clean district list), GET /api/districts/stats, GET /api/markets (district-filtered market list), GET /api/categories, WebSocket /ws/live."),
            ("backend/src/database/mongo.py", "Motor async MongoDB driver wrapper initializing client connection to mongodb://127.0.0.1:27017."),
            ("backend/Dockerfile", "Container definition building lightweight Python 3.10 runtime for FastAPI backend.")
        ]),
        ("C. scraper/ (Playwright ETL Scraper Engine)", [
            ("scraper/src/main.py", "Master ETL orchestrator. Controls execution flow: triggers Playwright scraper, collects extracted records, runs transformer cleanups, upserts records to MongoDB, and syncs batch updates to Google Sheets."),
            ("scraper/src/scrapers/vayal_scraper.py", "Core scraper implementation. Uses Playwright Chromium automation to navigate Vayal Agro tables, handle dynamic dropdown selections, and extract detail links."),
            ("scraper/src/parser/extractor.py", "Parses raw HTML tables, extracts commodity names, district names, min/max/modal prices, units, and dates."),
            ("scraper/src/sheets/google_sheets.py", "Manages Google Sheets synchronization using single-request batch updates (worksheet.batch_update), avoiding HTTP 429 quota errors."),
            ("scraper/src/config/constants.py", "Contains district mapping dictionaries (VAYAL_DISTRICT_MAPPING), target commodities, and configuration constants."),
            ("scraper/Dockerfile", "Docker container definition installing Python 3.10 and Chromium via RUN playwright install chromium.")
        ]),
        ("D. web_dashboard/ (HTML5 Interactive Dashboard)", [
            ("web_dashboard/index.html", "Single Page Application (SPA) built with Vanilla HTML5, CSS Glassmorphism, Chart.js, and JavaScript. Features live WebSocket badge indicator (🟢 Live HTTP on Vercel), price search filters (Category, District, City/Market, Target Date), historical price chart modal, and Tamil/English bilingual localization.")
        ])
    ]

    for mod_title, files in modules:
        add_heading_styled(doc, mod_title, level=3)
        for fname, fdesc in files:
            p_file = doc.add_paragraph()
            p_file.paragraph_format.left_indent = Inches(0.2)
            p_file.paragraph_format.space_after = Pt(4)
            r_fn = p_file.add_run(f"• {fname}: ")
            r_fn.bold = True
            r_fn.font.name = "Consolas"
            r_fn.font.color.rgb = RGBColor(30, 41, 59)
            p_file.add_run(fdesc)

    # Section 4: Docker Containerization Architecture
    add_heading_styled(doc, "4. Docker Containerization Architecture", level=1)
    doc.add_paragraph(
        "Docker containerization isolates each system component into lightweight, reproducible containers. "
        "The complete local deployment is managed via docker-compose.yml which orchestrates 4 interconnected services:"
    ).paragraph_format.space_after = Pt(6)

    add_code_block(doc, """# docker-compose.yml Architecture Summary
services:
  mongo:
    image: mongo:6.0
    container_name: harvesthub_mongo
    ports: ["27017:27017"]
    volumes: [mongo_data:/data/db]

  backend:
    build: ./backend
    container_name: harvesthub_backend
    ports: ["8000:8000"]
    environment: [MONGODB_URL=mongodb://mongo:27017]
    depends_on: [mongo]

  nginx:
    image: nginx:alpine
    container_name: harvesthub_nginx
    ports: ["80:80"]
    volumes: [./nginx/nginx.conf:/etc/nginx/nginx.conf:ro]
    depends_on: [backend]

  scraper:
    build: ./scraper
    container_name: harvesthub_scraper
    environment: [MONGODB_URL=mongodb://mongo:27017]
    depends_on: [mongo]""")

    doc.add_paragraph(
        "How Docker Network & Service Intercommunication Works:"
    ).paragraph_format.space_after = Pt(4)

    docker_points = [
        ("Container Isolation & Port Forwarding", "Outside host machines connect to Nginx on HTTP Port 80. Nginx proxies requests internally to http://backend:8000."),
        ("Internal Docker Network DNS", "Inside the Docker network, containers reference each other by service name (e.g. backend connects to MongoDB via mongodb://mongo:27017 instead of localhost)."),
        ("Persistent Named Volumes", "The mongo_data volume ensures database records persist even when containers are restarted or rebuilt."),
        ("WSL2 Resource Management (.wslconfig)", "To prevent WSL2 (VmmemWSL) from consuming excessive RAM on Windows hosts, C:\\Users\\Ranjith\\.wslconfig caps memory at 2GB, processors at 2, and swap at 1GB.")
    ]

    for dtitle, ddesc in docker_points:
        p_d = doc.add_paragraph()
        p_d.paragraph_format.left_indent = Inches(0.25)
        p_d.paragraph_format.space_after = Pt(4)
        r_dt = p_d.add_run(f"• {dtitle}: ")
        r_dt.bold = True
        r_dt.font.color.rgb = RGBColor(16, 114, 76)
        p_d.add_run(ddesc)

    # Section 5: Data Hierarchy & Normalization
    add_heading_styled(doc, "5. Data Hierarchy & Normalization Engine", level=1)
    doc.add_paragraph(
        "To provide accurate search and filter capabilities, the application enforces a strict administrative hierarchy:"
    ).paragraph_format.space_after = Pt(6)

    add_callout(doc, "Hierarchy Design Rule: 'Salem' is the District. 'Salem City' and 'Attur' are Markets under Salem District. Trailing 'City' is stripped from District names so top-level filters show clean districts (Salem, Namakkal, Erode, Coimbatore).", "DESIGN PATTERN")

    doc.add_paragraph(
        "Key Data Normalization Functions:"
    ).paragraph_format.space_after = Pt(4)

    norm_funcs = [
        ("_clean_district_name(d)", "Strips trailing 'City' / 'city' and converts text to clean Title Case. Converts 'salem city' -> 'Salem', 'namakkal city' -> 'Namakkal'."),
        ("_clean_market_name(m)", "Preserves full market titles in Title Case format. Converts 'salem city' -> 'Salem City'."),
        ("Batch Google Sheets Sync", "Groups all modified rows into a single batch_update call, avoiding Google Sheets HTTP 429 write quota limits."),
        ("Bulk Normalization Script (scratch/normalize_all_data.py)", "Scans and cleans all historical records across both MongoDB and Google Sheets, ensuring 100% data consistency.")
    ]

    for ftitle, fdesc in norm_funcs:
        p_f = doc.add_paragraph()
        p_f.paragraph_format.left_indent = Inches(0.25)
        p_f.paragraph_format.space_after = Pt(4)
        r_ft = p_f.add_run(f"• {ftitle}: ")
        r_ft.bold = True
        r_ft.font.name = "Consolas"
        r_ft.font.color.rgb = RGBColor(30, 41, 59)
        p_f.add_run(fdesc)

    # Section 6: Operational Command Cheatsheet
    add_heading_styled(doc, "6. Operational Developer Cheatsheet", level=1)
    doc.add_paragraph(
        "Common operational commands for building, running, normalizing, and deploying the platform:"
    ).paragraph_format.space_after = Pt(6)

    ops_commands = [
        ("Run Local Docker Stack", "run.bat"),
        ("Stop Local Docker Stack", "stop.bat"),
        ("Trigger Force Scraper Run", "python scraper/src/main.py --force"),
        ("Run Bulk Data Normalization", "python scratch/normalize_all_data.py"),
        ("Deploy to Vercel Production", "npx vercel --prod --yes"),
        ("Purge Vercel Production Cache", "curl -s \"https://harvesthubb.vercel.app/api/prices/latest?refresh=true\"")
    ]

    for cmd_title, cmd_code in ops_commands:
        p_c = doc.add_paragraph()
        p_c.paragraph_format.left_indent = Inches(0.25)
        p_c.paragraph_format.space_after = Pt(4)
        r_ct = p_c.add_run(f"• {cmd_title}: ")
        r_ct.bold = True
        r_ct.font.color.rgb = RGBColor(16, 114, 76)
        r_code = p_c.add_run(cmd_code)
        r_code.font.name = "Consolas"

    # Save document
    output_filename = "PROJECT_ARCHITECTURE_AND_CODEBASE_GUIDE.docx"
    output_path = os.path.join(os.path.dirname(__file__), "..", output_filename)
    doc.save(output_path)
    print(f"OK: Document successfully created at '{output_path}'")

if __name__ == "__main__":
    build_docx()
