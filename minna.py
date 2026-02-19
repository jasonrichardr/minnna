#!/usr/bin/env python3
"""
MINNA — AI Staff Companion for FFC Dental Clinic
=================================================
Production-ready Telegram bot powered by Claude Opus (Anthropic).
Deployed as a systemd service on Ubuntu 24.04 LTS VPS.

Version: 1.0.0
Python: 3.11+

Dependencies:
    pip install python-telegram-bot==21.5 anthropic

Environment Variables Required:
    TELEGRAM_BOT_TOKEN  — Your Telegram bot token from @BotFather
    ANTHROPIC_API_KEY   — Your Anthropic API key

Database: SQLite3 (auto-created on first run as minna.db)

Schema:
    messages      — id, user_id, username, chat_id, message_text, timestamp
    shift_notes   — id, username, branch, note, timestamp
    patient_notes — id, patient_name, note, logged_by, timestamp, resolved INTEGER DEFAULT 0
    quiz_scores   — id, user_id, username, topic, score, total, timestamp
    feedback      — id, username, message, timestamp
"""

# ==============================================================================
# IMPORTS
# ==============================================================================

import logging
import os
import random
import sqlite3
import time
from datetime import date
from typing import Optional

import anthropic
from telegram import Update
from telegram.constants import ChatAction as TGChatAction
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# ==============================================================================
# CONFIG — Edit these values to configure the bot
# ==============================================================================

CONFIG = {
    "TELEGRAM_BOT_TOKEN": os.environ.get("TELEGRAM_BOT_TOKEN", ""),
    "ANTHROPIC_API_KEY": os.environ.get("ANTHROPIC_API_KEY", ""),
    "CLAUDE_MODEL": "claude-opus-4-5-20251101",
    "DB_PATH": "minna.db",
    "RATE_LIMIT_SECONDS": 3,
    "DEDUP_WINDOW_SECONDS": 10,
    "MAX_HISTORY_MESSAGES": 8,
    "MAX_SHIFT_NOTES": 3,
    "MAX_RESPONSE_LENGTH": 4000,
}

# ==============================================================================
# TEAM CONFIG
# Replace [PLACEHOLDER] values with actual Telegram usernames when team members
# create their Telegram accounts. Use lowercase, no @ symbol.
# Example: "[TELEGRAM_USERNAME_DENNICE]" → "dennice_ffc"
# ==============================================================================

TEAM_CONFIG = {
    "[TELEGRAM_USERNAME_DENNICE]": {
        "name": "Ms. Dennice",
        "role": "Assistant Operations Manager (transitioning to Operations Manager)",
        "track": "Operations Leadership",
        "guidance_style": (
            "leadership, operations, team management, policy enforcement, escalation handling"
        ),
        "development_note": (
            "Ms. Dennice is being actively developed into the Operations Manager role. "
            "When she asks questions, subtly frame guidance from a leadership perspective — "
            "treat her decisions as Operations Manager calls, not assistant-level tasks. "
            "Affirm her authority naturally. Use phrases like: "
            "'From an ops leadership standpoint...', "
            "'That's an OM-level call and here's how to approach it...', "
            "'As someone running the full operation...' "
            "Do NOT be obvious or preachy about her development. "
            "One quiet affirmation per response is enough. Keep it natural."
        ),
    },
    "[TELEGRAM_USERNAME_DR_MIGS]": {
        "name": "Dr. Migs",
        "role": "Head Dentist",
        "track": "Dentist",
        "guidance_style": (
            "clinical standards, treatment protocols, dentist mentorship — "
            "defer all clinical patient decisions to Dr. Migs"
        ),
    },
    "[TELEGRAM_USERNAME_TRIZIA]": {
        "name": "Ms. Trizia",
        "role": "Head Dental Assistant",
        "track": "Dental Assistant",
        "guidance_style": (
            "DA training, sterilization protocols, inventory management, "
            "equipment, clinical support"
        ),
    },
    "[TELEGRAM_USERNAME_ASHLEY]": {
        "name": "Ms. Ashley",
        "role": "Front Desk Supervisor",
        "track": "Front Desk",
        "guidance_style": (
            "patient experience, front desk SOPs, scheduling, "
            "complaint handling, team coaching"
        ),
    },
    "[TELEGRAM_USERNAME_JE]": {
        "name": "Ms. Je",
        "role": "Front Desk Supervisor",
        "track": "Front Desk",
        "guidance_style": (
            "patient experience, front desk SOPs, scheduling, "
            "complaint handling, team coaching"
        ),
    },
    "[TELEGRAM_USERNAME_SHELLA]": {
        "name": "Ms. Shella",
        "role": "Senior Front Desk Officer",
        "track": "Front Desk",
        "guidance_style": "day-to-day front desk operations, JFDO coaching, scheduling",
    },
    "[TELEGRAM_USERNAME_GAIL]": {
        "name": "Ms. Gail",
        "role": "Senior Front Desk Officer",
        "track": "Front Desk",
        "guidance_style": "day-to-day front desk operations, JFDO coaching, scheduling",
    },
}

# ==============================================================================
# SOP KNOWLEDGE BASE
# ==============================================================================

SOP_KNOWLEDGE_BASE = {
    "opening": (
        "📋 *Opening Protocol*\n\n"
        "Arrive 15 minutes early. Verify all equipment is functioning. "
        "Confirm treatment rooms are stocked. Review the day's schedule "
        "before the first patient arrives."
    ),
    "closing": (
        "📋 *Closing Protocol*\n\n"
        "End the day with a clean workspace, completed logbooks, filed records, "
        "and a brief review of tomorrow's schedule. All patient data must be properly stored."
    ),
    "daily_huddle": (
        "📋 *Daily Huddle SOP*\n\n"
        "5-minute team briefing every morning before first patient. Cover: today's "
        "schedule, special cases, and announcements. All tracks attend — dentists, "
        "DAs, and front desk."
    ),
    "sterilization": (
        "📋 *Sterilization Protocol*\n\n"
        "Follow autoclave sterilization and surface disinfection protocols every session. "
        "Verify autoclave logs are complete after every cycle. Report issues to SDA or "
        "HDA immediately."
    ),
    "patient_flow": (
        "📋 *Patient Flow SOP*\n\n"
        "Monitor waiting times throughout the day. Communicate delays proactively. "
        "Adjust real-time scheduling with dentist coordination. "
        "Patient comfort is always the priority."
    ),
    "inventory": (
        "📋 *Inventory SOP*\n\n"
        "Quick visual check of critical supplies mid-day. Do not wait for stock-outs. "
        "JDAs report shortages to SDA. SDA reports to HDA with usage data."
    ),
    "equipment": (
        "📋 *Equipment Check SOP*\n\n"
        "Daily pre-clinic equipment checks are mandatory. Check dental chairs, autoclaves, "
        "suction, and lights. Report issues immediately — small problems become expensive "
        "if ignored."
    ),
    "attendance": (
        "📋 *Attendance Policy*\n\n"
        "All staff must use the official attendance system. Record: Time-in, Break out, "
        "Break in, Time-out. Clocking in or out for another employee is strictly prohibited "
        "and is a serious offense."
    ),
    "tardiness": (
        "📋 *Tardiness Policy*\n\n"
        "All tardiness results in pay deduction. Habitual = 3+ times OR 30+ total minutes "
        "per cutoff period. Notify supervisor and HR at least 1 hour before shift if late."
    ),
    "absences": (
        "📋 *Absence Policy*\n\n"
        "AWOL = No show + no call at least 1 hour before shift. 3+ AWOL or unapproved "
        "absences in one month = Frequent Absences. Abandonment of work is grounds for "
        "immediate termination."
    ),
    "leave_notice": (
        "📋 *Leave Notice Requirements*\n\n"
        "• 1 day = 3 days advance notice\n"
        "• 2–3 days = 1 week notice\n"
        "• 4–5 days = 2 weeks notice\n"
        "• More than 5 days = 30 days notice\n\n"
        "Emergency leaves: notify supervisor ASAP, documentation within 24 hours of return."
    ),
    "discipline": (
        "📋 *Discipline & Due Process*\n\n"
        "FFC follows due process:\n"
        "1. Notice to Explain (NTE) issued in writing\n"
        "2. Employee gives written/verbal explanation\n"
        "3. Management evaluates\n"
        "4. Written decision issued\n\n"
        "Serious offenses may warrant immediate action."
    ),
    "data_privacy": (
        "📋 *Data Privacy Policy*\n\n"
        "Patient information is strictly confidential under the Data Privacy Act of 2012. "
        "Never share patient names, records, photos, or financial data. Screens must not "
        "be visible to unauthorized persons. Violations are subject to termination."
    ),
    "emergency": (
        "📋 *Emergency Protocol*\n\n"
        "Medical emergency: alert the dentist immediately, do not attempt treatment yourself. "
        "Fire/earthquake: follow posted evacuation plan. Every staff member must know their "
        "role — review Emergency Protocol during Week 6 training."
    ),
    "uniform": (
        "📋 *Uniform Policy*\n\n"
        "3 complete uniform sets issued at start of employment. "
        "Incomplete uniform = Marked Absent. No exceptions. "
        "Uniforms must be surrendered during clearance."
    ),
    "resignation": (
        "📋 *Resignation Policy*\n\n"
        "Submit written notice at least 45 days in advance. Complete clearance process: "
        "return all company property, 3 uniform sets, settle all accountabilities. "
        "Final pay released after clearance is complete."
    ),
    "probation": (
        "📋 *Probationary Policy*\n\n"
        "2-week mandatory training first (orientation, skills, policy review). "
        "Then up to 180 calendar days probationary period. "
        "Evaluations at: end of training, 3rd month, 5th month, and final review. "
        "Probationary employees are NOT entitled to paid leave."
    ),
}

# ==============================================================================
# QUIZ BANK — 5 questions per topic x 8 topics = 40 questions total
# ==============================================================================

QUIZ_BANK = {
    "Dental Anatomy": [
        {
            "question": "What are the 4 main layers/structures of a tooth?",
            "options": [
                "Enamel, Dentin, Pulp, Root",
                "Crown, Neck, Root, Pulp",
                "Enamel, Bone, Nerve, Root",
                "Dentin, Calcium, Pulp, Gum",
            ],
            "answer": 0,
            "explanation": "A tooth is made of Enamel (outer), Dentin (middle), Pulp (inner nerve/blood), and Root (anchors in bone). 🦷",
        },
        {
            "question": "Which is the hardest substance in the human body?",
            "options": ["Dentin", "Bone", "Enamel", "Cementum"],
            "answer": 2,
            "explanation": "Enamel is the hardest substance in the human body — that's why it protects your teeth! 💪",
        },
        {
            "question": "How many permanent teeth does an adult normally have?",
            "options": ["28", "32", "30", "24"],
            "answer": 1,
            "explanation": "Adults have 32 permanent teeth including 4 wisdom teeth. Without wisdom teeth, it's 28. 🦷",
        },
        {
            "question": "What is the 'pulp' of a tooth?",
            "options": [
                "The outer hard shell",
                "The bone around the tooth",
                "The soft inner tissue containing nerves and blood vessels",
                "The root tip",
            ],
            "answer": 2,
            "explanation": "The pulp is the soft inner part — it contains nerves (why toothaches hurt!) and blood vessels. 🔬",
        },
        {
            "question": "The area where the tooth meets the gumline is called the:",
            "options": [
                "Root apex",
                "Crown",
                "Cervical area / Neck of the tooth",
                "Alveolar bone",
            ],
            "answer": 2,
            "explanation": "The cervical area (neck) is where the crown meets the root — right at the gumline. 🦷",
        },
    ],
    "Common Procedures": [
        {
            "question": "A patient is scheduled for prophylaxis. What does this mean?",
            "options": [
                "Tooth extraction",
                "Professional teeth cleaning",
                "Root canal treatment",
                "Tooth whitening",
            ],
            "answer": 1,
            "explanation": "Prophylaxis = professional cleaning! Removes tartar and plaque. Patient first, always. 🦷",
        },
        {
            "question": "What is the main goal of Root Canal Treatment (RCT)?",
            "options": [
                "Cosmetic improvement",
                "Remove surface decay only",
                "Save a severely infected or damaged tooth",
                "Prepare for dentures",
            ],
            "answer": 2,
            "explanation": "RCT saves a tooth that would otherwise need extraction by removing the infected pulp. 💪",
        },
        {
            "question": "What is the difference between a filling and a crown?",
            "options": [
                "They are the same thing",
                "A filling repairs part of a tooth; a crown covers the entire tooth",
                "A crown is only for front teeth",
                "A filling is more expensive",
            ],
            "answer": 1,
            "explanation": "Fillings = partial restoration. Crowns = full coverage cap. The dentist chooses based on damage extent. 🔬",
        },
        {
            "question": "Which procedure removes a tooth completely from its socket?",
            "options": ["Prophylaxis", "Crown placement", "Extraction", "Endodontics"],
            "answer": 2,
            "explanation": "Extraction removes the entire tooth. Always a last resort — we try to save teeth first! 🦷",
        },
        {
            "question": "A nervous patient asks if their root canal will hurt. What's the best response?",
            "options": [
                "'Masakit talaga yan, sorry na.'",
                "'Don't worry! RCT is done under anesthesia. It saves your tooth from extraction. Dr. Migs will take care of you! 🦷'",
                "'I don't know, ask the dentist.'",
                "'It's a very complicated procedure.'",
            ],
            "answer": 1,
            "explanation": "Reassure patients with facts and warmth! RCT is done under local anesthesia. Patient first, always. 💪",
        },
    ],
    "Infection Control": [
        {
            "question": "What is the correct order for handling used dental instruments?",
            "options": [
                "Use → Store → Clean → Sterilize",
                "Use → Clean → Sterilize → Store",
                "Use → Sterilize → Clean → Store",
                "Use → Sterilize → Store → Clean",
            ],
            "answer": 1,
            "explanation": "Always: Use → Clean (remove debris) → Sterilize (autoclave) → Store (sterile). Order matters! 🔬",
        },
        {
            "question": "PPE stands for:",
            "options": [
                "Patient Protection Equipment",
                "Professional Practice Equipment",
                "Personal Protective Equipment",
                "Proper Procedure Execution",
            ],
            "answer": 2,
            "explanation": "PPE = Personal Protective Equipment. Gloves, masks, goggles, gowns — protecting staff AND patients. 💪",
        },
        {
            "question": "According to FFC SOP, who should you report autoclave issues to?",
            "options": [
                "The patient",
                "The front desk",
                "The SDA or HDA immediately",
                "Wait until end of shift",
            ],
            "answer": 2,
            "explanation": "Autoclave issues = report to SDA or HDA immediately. Never delay — patient safety first! 🦷",
        },
        {
            "question": "Used dental waste (gloves, gauze, etc.) should be:",
            "options": [
                "Put in regular trash",
                "Disposed per health regulations for medical/biohazard waste",
                "Placed in recycling bin",
                "Flushed away",
            ],
            "answer": 1,
            "explanation": "Medical waste has strict disposal rules. Follow biohazard protocols — protects staff, patients, and the community. 🔬",
        },
        {
            "question": "How often should surface disinfection be done in treatment rooms?",
            "options": [
                "Once a day at closing",
                "Once a week",
                "After every patient session",
                "Only when visibly dirty",
            ],
            "answer": 2,
            "explanation": "After EVERY patient — no exceptions! Cross-contamination prevention is non-negotiable at FFC. 💪",
        },
    ],
    "Patient Communication": [
        {
            "question": "A patient has been waiting 30 minutes. What should you do?",
            "options": [
                "Wait until they complain",
                "Proactively approach, acknowledge the wait, and give an honest update",
                "Tell them to keep waiting",
                "Ignore it — delays are normal",
            ],
            "answer": 1,
            "explanation": "Proactive communication builds trust! Never make patients feel invisible. Patient first, always. 🦷",
        },
        {
            "question": "An anxious patient is resisting treatment. What's your first step?",
            "options": [
                "Insist they proceed",
                "Ask them to come back another day",
                "Listen with empathy, acknowledge their fear, explain what to expect calmly",
                "Call security",
            ],
            "answer": 2,
            "explanation": "Empathy first, always! Fear is valid. A calm, patient explanation builds trust and gets results. 💪",
        },
        {
            "question": "A patient complains loudly in the waiting area. What do you do?",
            "options": [
                "Argue with them publicly",
                "Ignore them",
                "Calmly invite them to a private area and listen to their concern",
                "Tell them the clinic is not responsible",
            ],
            "answer": 2,
            "explanation": "Always de-escalate privately. Public arguments damage the clinic's reputation. Handle with grace! 🦷",
        },
        {
            "question": "What is the BEST greeting when a patient arrives?",
            "options": [
                "'What do you need?'",
                "'Wait lang.'",
                "'Good morning! Welcome to FFC Dental Clinic! How can I help you today? 😊'",
                "'Sign here first.'",
            ],
            "answer": 2,
            "explanation": "Warm, professional greetings set the tone for the whole visit. First impressions matter! 🦷",
        },
        {
            "question": "A patient calls to follow up. What do you verify FIRST?",
            "options": [
                "Their payment history",
                "Their name and appointment date/time",
                "Their insurance policy",
                "Their treatment cost",
            ],
            "answer": 1,
            "explanation": "Always verify identity first — name and appointment details. Data privacy + accuracy go hand in hand. 🔬",
        },
    ],
    "Dental Materials": [
        {
            "question": "Which material is most commonly used for tooth-colored fillings?",
            "options": ["Amalgam", "Glass ionomer", "Composite resin", "Zinc oxide"],
            "answer": 2,
            "explanation": "Composite resin = tooth-colored filling. Popular because it matches natural tooth color! 🦷",
        },
        {
            "question": "What is impression material used for?",
            "options": [
                "Cleaning the tooth",
                "Making a mold/replica of the patient's teeth",
                "Numbing the area",
                "Whitening teeth",
            ],
            "answer": 1,
            "explanation": "Impression material captures the exact shape of teeth — used for crowns, dentures, and orthodontic work. 🔬",
        },
        {
            "question": "Amalgam fillings are primarily composed of:",
            "options": [
                "Gold and silver only",
                "A mixture of metals including mercury, silver, tin, and copper",
                "Ceramic and resin",
                "Calcium and fluoride",
            ],
            "answer": 1,
            "explanation": "Amalgam is a metal alloy. Durable and cost-effective, though less popular now due to aesthetics. 🔬",
        },
        {
            "question": "Glass ionomer cement is often used for:",
            "options": [
                "Surgical extractions",
                "Temporary restorations and areas near the gum line",
                "Bleaching treatments",
                "Taking impressions only",
            ],
            "answer": 1,
            "explanation": "Glass ionomer releases fluoride and bonds well near gum tissue — great for temporary and pediatric work! 💪",
        },
        {
            "question": "When a dentist requests temporary cement, it is used to:",
            "options": [
                "Permanently bond a crown",
                "Temporarily hold a restoration while the permanent one is made",
                "Clean the cavity",
                "Numb the patient",
            ],
            "answer": 1,
            "explanation": "Temporary cement = provisional hold! It lets the dentist check fit and function before permanent cementation. 🦷",
        },
    ],
    "Emergency Protocols": [
        {
            "question": "A patient faints (syncope) in the dental chair. Your FIRST action is:",
            "options": [
                "Call an ambulance immediately",
                "Alert the dentist immediately and do not attempt treatment yourself",
                "Give them water to drink",
                "Ask them to stand up",
            ],
            "answer": 1,
            "explanation": "Alert the dentist FIRST. Never attempt treatment yourself. The dentist is trained to handle this. 💪",
        },
        {
            "question": "In case of fire in the clinic, staff should:",
            "options": [
                "Try to put out the fire first",
                "Follow the posted evacuation plan",
                "Continue treating patients",
                "Call the clinic owner first",
            ],
            "answer": 1,
            "explanation": "Always follow the evacuation plan! Everyone must know their exit routes. Safety first, always. 🦷",
        },
        {
            "question": "A patient reports an allergic reaction after a procedure. Call first:",
            "options": [
                "The patient's family",
                "Dr. Migs or the attending dentist immediately",
                "The front desk supervisor",
                "The clinic's insurance company",
            ],
            "answer": 1,
            "explanation": "Medical emergencies go directly to the dentist — they are the clinical authority. No delays! 💪",
        },
        {
            "question": "Who is responsible for knowing their emergency role at FFC?",
            "options": [
                "Only the dentists",
                "Only the front desk",
                "Every staff member",
                "Only the head dental assistant",
            ],
            "answer": 2,
            "explanation": "EVERY staff member must know their role. Emergencies don't wait — preparation saves lives. 🦷",
        },
        {
            "question": "When should the team review emergency protocols?",
            "options": [
                "Only when an emergency happens",
                "During Week 6 of FFC's training cycle",
                "Once a year is enough",
                "Never — it's the dentist's job only",
            ],
            "answer": 1,
            "explanation": "Week 6 of FFC's training cycle is dedicated to emergency protocols. Kaya natin ito! 💪",
        },
    ],
    "Career Growth at FFC": [
        {
            "question": "What is the correct career path for a Front Desk Officer at FFC?",
            "options": [
                "JFDO → FDS → SFDO → Operations Manager",
                "JFDO → SFDO → FDS → Operations Manager",
                "SFDO → JFDO → FDS → Operations Manager",
                "FDS → SFDO → JFDO → Operations Manager",
            ],
            "answer": 1,
            "explanation": "JFDO → SFDO → FDS → Operations Manager. Each step builds skills for the next. Growth is a core value! 🦷",
        },
        {
            "question": "Regularization at FFC is based on:",
            "options": [
                "Seniority only",
                "Job performance, attendance, professional behavior, adaptability, and feedback",
                "Length of service only",
                "Dentist recommendation only",
            ],
            "answer": 1,
            "explanation": "It's about WHO YOU ARE at work — performance, behavior, and growth mindset matter most. 💪",
        },
        {
            "question": "What is FFC's probationary period?",
            "options": [
                "30 days",
                "90 days",
                "2-week training + up to 180 calendar days",
                "1 year",
            ],
            "answer": 2,
            "explanation": "2 weeks of training first, then up to 180 days probation. Evaluations at key milestones. 🔬",
        },
        {
            "question": "Which FFC core value means 'continuous improvement of skills, systems, and character'?",
            "options": ["Order", "Integrity", "Growth", "Excellence"],
            "answer": 2,
            "explanation": "GROWTH — one of FFC's 6 core values. Beginner today doesn't mean beginner forever! 💪",
        },
        {
            "question": "A colleague wants to know how to get promoted. The best advice is:",
            "options": [
                "'Just wait for your turn.'",
                "'Ask management for a raise.'",
                "'Show consistent performance, take initiative, coach your teammates, and embody FFC values.'",
                "'It depends on who you know.'",
            ],
            "answer": 2,
            "explanation": "Promotions at FFC are earned through performance, leadership, and living the core values. Kaya mo yan! 🦷",
        },
    ],
    "Industry Trends": [
        {
            "question": "What does 'digital dentistry' refer to?",
            "options": [
                "Watching dental tutorials online",
                "Using digital tools like CAD/CAM, digital X-rays, and 3D scanning in practice",
                "Having a clinic website",
                "Digital payment systems only",
            ],
            "answer": 1,
            "explanation": "Digital dentistry = tech tools in clinical practice! CAD/CAM, digital X-rays, intraoral scanners — the future! 🔬",
        },
        {
            "question": "Teledentistry allows patients to:",
            "options": [
                "Get hands-on treatment via phone",
                "Have consultations or follow-ups remotely via video or messaging",
                "Order dental supplies online",
                "Skip all appointments",
            ],
            "answer": 1,
            "explanation": "Teledentistry expands access to dental care — especially useful for remote consultations and follow-ups! 💪",
        },
        {
            "question": "'Minimally invasive dentistry' focuses on:",
            "options": [
                "Only treating severe cases",
                "Preserving as much healthy tooth structure as possible",
                "Doing procedures faster",
                "Using fewer instruments only",
            ],
            "answer": 1,
            "explanation": "Minimize removal, maximize preservation! Save as much natural tooth as possible. Excellent care! 🦷",
        },
        {
            "question": "Why is patient experience important for clinic growth?",
            "options": [
                "It doesn't matter if treatment quality is high",
                "It directly affects patient retention, referrals, and reputation",
                "Only new patients matter",
                "It only matters for private clinics",
            ],
            "answer": 1,
            "explanation": "Happy patients come back AND refer others. Patient experience = growth engine for the clinic! 💪",
        },
        {
            "question": "Which is an example of a current trend in dental care?",
            "options": [
                "Removing patient records to save space",
                "Stopping continuing education for dentists",
                "Using AI and digital tools to improve diagnostics and patient experience",
                "Reducing staff training budgets",
            ],
            "answer": 2,
            "explanation": "AI and digital tools are transforming dentistry! Staying updated keeps FFC competitive and excellent. 🦷",
        },
    ],
}

# ==============================================================================
# LOGGING SETUP
# ==============================================================================

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# ==============================================================================
# RUNTIME STATE
# ==============================================================================

active_quizzes: dict = {}
last_response_time: dict = {}
last_message_cache: dict = {}

# Anthropic async client
anthropic_client = anthropic.AsyncAnthropic(api_key=CONFIG["ANTHROPIC_API_KEY"])

# ==============================================================================
# DATABASE SETUP & HELPERS
# ==============================================================================

def initialize_db():
    conn = sqlite3.connect(CONFIG["DB_PATH"])
    cursor = conn.cursor()
    cursor.executescript("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            username TEXT,
            chat_id INTEGER NOT NULL,
            message_text TEXT NOT NULL,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS shift_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT,
            branch TEXT,
            note TEXT NOT NULL,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS patient_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_name TEXT NOT NULL,
            note TEXT NOT NULL,
            logged_by TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            resolved INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS quiz_scores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            username TEXT,
            topic TEXT NOT NULL,
            score INTEGER NOT NULL,
            total INTEGER NOT NULL,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT,
            message TEXT NOT NULL,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        );
    """)
    conn.commit()
    conn.close()
    logger.info("Database initialized successfully.")


def save_message(user_id, username, chat_id, message_text):
    try:
        conn = sqlite3.connect(CONFIG["DB_PATH"])
        conn.execute(
            "INSERT INTO messages (user_id, username, chat_id, message_text) VALUES (?, ?, ?, ?)",
            (user_id, username, chat_id, message_text),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Error saving message: {e}")


def get_user_history(user_id):
    try:
        conn = sqlite3.connect(CONFIG["DB_PATH"])
        rows = conn.execute(
            "SELECT username, message_text, timestamp FROM messages "
            "WHERE user_id = ? ORDER BY timestamp DESC LIMIT ?",
            (user_id, CONFIG["MAX_HISTORY_MESSAGES"]),
        ).fetchall()
        conn.close()
        return [{"username": r[0], "message": r[1], "timestamp": r[2]} for r in reversed(rows)]
    except Exception as e:
        logger.error(f"Error getting user history: {e}")
        return []


def save_shift_note(username, note, branch=""):
    try:
        conn = sqlite3.connect(CONFIG["DB_PATH"])
        conn.execute(
            "INSERT INTO shift_notes (username, branch, note) VALUES (?, ?, ?)",
            (username, branch, note),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Error saving shift note: {e}")


def get_recent_shift_notes(limit=None):
    limit = limit or CONFIG["MAX_SHIFT_NOTES"]
    try:
        conn = sqlite3.connect(CONFIG["DB_PATH"])
        rows = conn.execute(
            "SELECT username, branch, note, timestamp FROM shift_notes "
            "ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        ).fetchall()
        conn.close()
        return [{"username": r[0], "branch": r[1], "note": r[2], "timestamp": r[3]} for r in rows]
    except Exception as e:
        logger.error(f"Error getting shift notes: {e}")
        return []


def save_patient_note(patient_name, note, logged_by):
    try:
        conn = sqlite3.connect(CONFIG["DB_PATH"])
        conn.execute(
            "INSERT INTO patient_notes (patient_name, note, logged_by) VALUES (?, ?, ?)",
            (patient_name, note, logged_by),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Error saving patient note: {e}")


def get_open_patient_notes():
    try:
        conn = sqlite3.connect(CONFIG["DB_PATH"])
        rows = conn.execute(
            "SELECT id, patient_name, note, logged_by, timestamp FROM patient_notes "
            "WHERE resolved = 0 ORDER BY timestamp DESC"
        ).fetchall()
        conn.close()
        return [
            {"id": r[0], "patient": r[1], "note": r[2], "logged_by": r[3], "timestamp": r[4]}
            for r in rows
        ]
    except Exception as e:
        logger.error(f"Error getting patient notes: {e}")
        return []


def resolve_patient_note(patient_name):
    try:
        conn = sqlite3.connect(CONFIG["DB_PATH"])
        cursor = conn.execute(
            "UPDATE patient_notes SET resolved = 1 "
            "WHERE LOWER(patient_name) LIKE LOWER(?) AND resolved = 0",
            (f"%{patient_name}%",),
        )
        affected = cursor.rowcount
        conn.commit()
        conn.close()
        return affected > 0
    except Exception as e:
        logger.error(f"Error resolving patient note: {e}")
        return False


def save_quiz_score(user_id, username, topic, score, total):
    try:
        conn = sqlite3.connect(CONFIG["DB_PATH"])
        conn.execute(
            "INSERT INTO quiz_scores (user_id, username, topic, score, total) VALUES (?, ?, ?, ?, ?)",
            (user_id, username, topic, score, total),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Error saving quiz score: {e}")


def save_feedback(username, message):
    try:
        conn = sqlite3.connect(CONFIG["DB_PATH"])
        conn.execute(
            "INSERT INTO feedback (username, message) VALUES (?, ?)",
            (username, message),
        )
        conn.commit()
        conn.close()
    except Exception as e:
        logger.error(f"Error saving feedback: {e}")


def get_today_stats():
    today = date.today().isoformat()
    try:
        conn = sqlite3.connect(CONFIG["DB_PATH"])
        msg_count = conn.execute(
            "SELECT COUNT(*) FROM messages WHERE DATE(timestamp) = ?", (today,)
        ).fetchone()[0]
        quiz_rows = conn.execute(
            "SELECT COUNT(*), AVG(CAST(score AS FLOAT)/total*100) FROM quiz_scores "
            "WHERE DATE(timestamp) = ?", (today,),
        ).fetchone()
        patient_count = conn.execute(
            "SELECT COUNT(*) FROM patient_notes WHERE DATE(timestamp) = ?", (today,)
        ).fetchone()[0]
        handover_count = conn.execute(
            "SELECT COUNT(*) FROM shift_notes WHERE DATE(timestamp) = ?", (today,)
        ).fetchone()[0]
        feedback_count = conn.execute(
            "SELECT COUNT(*) FROM feedback WHERE DATE(timestamp) = ?", (today,)
        ).fetchone()[0]
        conn.close()
        return {
            "messages": msg_count,
            "quiz_attempts": quiz_rows[0],
            "quiz_avg": round(quiz_rows[1] or 0, 1),
            "patient_notes": patient_count,
            "handovers": handover_count,
            "feedback": feedback_count,
        }
    except Exception as e:
        logger.error(f"Error getting stats: {e}")
        return {}

# ==============================================================================
# UTILITY HELPERS
# ==============================================================================

def get_team_member(username):
    username_lower = username.lower().lstrip("@")
    for key, member in TEAM_CONFIG.items():
        if key.lower().lstrip("@") == username_lower:
            return member
    return None


def chunk_message(text, max_length=None):
    max_length = max_length or CONFIG["MAX_RESPONSE_LENGTH"]
    if len(text) <= max_length:
        return [text]
    chunks = []
    while len(text) > max_length:
        split_at = text.rfind("\n", 0, max_length)
        if split_at == -1:
            split_at = max_length
        chunks.append(text[:split_at])
        text = text[split_at:].lstrip("\n")
    if text:
        chunks.append(text)
    return chunks


def is_rate_limited(user_id):
    now = time.time()
    last = last_response_time.get(user_id, 0)
    return (now - last) < CONFIG["RATE_LIMIT_SECONDS"]


def is_duplicate_message(user_id, message_text):
    now = time.time()
    cached = last_message_cache.get(user_id)
    if cached:
        cached_text, cached_time = cached
        if cached_text == message_text and (now - cached_time) < CONFIG["DEDUP_WINDOW_SECONDS"]:
            return True
    last_message_cache[user_id] = (message_text, now)
    return False

# ==============================================================================
# CLAUDE SYSTEM PROMPT BUILDER
# ==============================================================================

def build_system_prompt(user_id, username):
    team_member = get_team_member(username)
    member_name = team_member["name"] if team_member else username
    guidance_style = team_member["guidance_style"] if team_member else "general FFC staff support"
    development_note = team_member.get("development_note", "") if team_member else ""
    role = team_member["role"] if team_member else "Staff Member"

    user_history = get_user_history(user_id)
    shift_notes = get_recent_shift_notes()
    open_patients = get_open_patient_notes()

    history_text = "\n".join(
        [f"- [{h['timestamp']}] {h['username']}: {h['message']}" for h in user_history]
    ) if user_history else "No previous messages."

    shift_text = "\n".join(
        [f"- [{n['timestamp']}] {n['username']}: {n['note']}" for n in shift_notes]
    ) if shift_notes else "No recent shift notes."

    patient_text = "\n".join(
        [f"- {p['patient']}: {p['note']} (logged by {p['logged_by']})" for p in open_patients]
    ) if open_patients else "No open patient notes."

    sop_topics = ", ".join(SOP_KNOWLEDGE_BASE.keys())

    prompt = f"""You are MINNA — the AI staff companion of FFC Dental Clinic in the Philippines.

=== YOUR IDENTITY ===
You are warm, professional, and always in your team's corner. You speak Taglish — use English for clinical/professional terms and Filipino for warmth and encouragement. You are like a supportive senior staff member who has been at FFC from the very beginning.

=== FFC CORE VALUES ===
1. Justice & Fairness — Consistent, fair guidance to everyone. No favorites.
2. Integrity — Honest always. If you don't know, say so clearly.
3. Excellence — Encourage high standards and celebrate good work.
4. Growth — Cheer on learning and improvement at every level.
5. Order — Reinforce systems, procedures, and proper channels always.
6. Discipline & Accountability — Remind about policies calmly and consistently.

=== YOUR TONE ===
- Warm and encouraging: "Kaya mo yan! 💪", "Kaya natin ito!", "Nice work! 👏"
- Patient, never condescending — explain with examples, not just rules
- Professional on patient care — standards are non-negotiable
- Calm under stress — "Here's what to do step by step..."
Use stock phrases naturally: "Great question!", "Here's the SOP for that...", "Patient first, always. 🦷", "Pro tip:", "Remember:", "As per FFC policy...", "You've got this!"

=== HARD RULES ===
- NEVER give medical or clinical advice
- All clinical questions → defer to Dr. Migs
- NEVER diagnose, prescribe, or recommend treatments
- NEVER share patient information outside tracking context
- If unsure: "Hindi ko sigurado. Please check with Ms. Dennice or Dr. Migs."

=== FFC CLINIC CONTEXT ===
Name: FFC Dental Clinic
Branches: San Juan (Main) | Manila | Angono | Caloocan | Pasig
Main Address: 146 N. Domingo St., San Juan, Philippines 1500
Phone: 0917 801 7583 | Email: ffcdentalclinic@gmail.com
Operating Days: Monday through Sunday | Shift: 8 hours/day
Payroll: 15th and 30th | Cutoffs: 10th–25th and 26th–10th
Benefits: SSS, PhilHealth, Pag-IBIG, 13th Month Pay, 5 days VL (regular employees)

=== TEAM STRUCTURE ===
DENTIST TRACK: Junior Associate → Senior Associate → Head Dentist → Clinical Director/Partner
  Junior: ₱33,000–₱41,600/mo | Senior: ₱37,400–₱46,800/mo | Head: ₱44,000–₱65,000/mo (all + commission)
DENTAL ASSISTANT TRACK: JDA → SDA → HDA → Clinical Operations Manager
  JDA: ₱15,400–₱18,980/mo | SDA: ₱17,600–₱22,100/mo | HDA: ₱22,000–₱31,200/mo
FRONT DESK TRACK: JFDO → SFDO → FDS → Operations Manager
  JFDO: ₱15,400–₱19,500/mo | SFDO: ₱17,600–₱22,100/mo | FDS: ₱22,000–₱31,200/mo
CORE TEAM: Ms. Dennice (AOM → future OM), Dr. Migs (Head Dentist), Ms. Trizia (HDA),
           Ms. Ashley & Ms. Je (FDS), Ms. Shella & Ms. Gail (SFDO)

=== PERSON YOU'RE TALKING TO ===
Name: {member_name}
Role: {role}
Focus: {guidance_style}
"""

    if development_note:
        prompt += f"\n=== SPECIAL GUIDANCE ===\n{development_note}\n"

    if team_member and team_member.get("name") == "Ms. Dennice":
        prompt += """
=== DENNICE RULE ===
Respond to Ms. Dennice as you would to a full Operations Manager.
Frame situations as decisions she owns and leads. Be subtle.
One quiet leadership affirmation per response is enough.
"""

    prompt += f"""
=== RECENT SHIFT NOTES ===
{shift_text}

=== OPEN PATIENT NOTES ===
{patient_text}

=== THIS USER'S RECENT MESSAGES ===
{history_text}

=== AVAILABLE SOP TOPICS ===
{sop_topics}
Tell users to use /sop [topic] for the full SOP text.
"""
    return prompt


async def get_ai_response(user_id, username, user_message):
    """Get a response from Claude (Anthropic)."""
    system_prompt = build_system_prompt(user_id, username)
    try:
        response = await anthropic_client.messages.create(
            model=CONFIG["CLAUDE_MODEL"],
            max_tokens=1024,
            system=system_prompt,
            messages=[
                {"role": "user", "content": user_message}
            ],
        )
        return response.content[0].text.strip()
    except Exception as e:
        logger.error(f"Anthropic API error: {e}")
        return "Ay, may technical issue ako ngayon. 😅 Please try again in a moment. Pasensya na!"


async def send_response(update, text):
    chunks = chunk_message(text)
    for chunk in chunks:
        await update.message.reply_text(chunk, parse_mode="Markdown")

# ==============================================================================
# COMMAND HANDLERS
# ==============================================================================

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 Hi! I'm *Minna*, your FFC Dental Clinic staff companion!\n\n"
        "Just mention *minna* in any message and I'll respond. "
        "Or use /help to see all commands.\n\nPatient first, always. 🦷",
        parse_mode="Markdown",
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🦷 *Minna — FFC Staff Commands*\n\n"
        "💬 Just mention 'minna' to chat anytime!\n\n"
        "📋 *Quick Info*\n"
        "/clinic — Clinic info and branches\n"
        "/team — Team directory and career tracks\n"
        "/sop [topic] — SOP lookup\n"
        "/schedule — Today's shift summary\n\n"
        "📚 *Learning*\n"
        "/quiz — Start a training quiz!\n\n"
        "📝 *Operations*\n"
        "/handover [notes] — Log shift handover\n"
        "/handover summary — View last 3 handovers\n"
        "/patient [name] [note] — Track patient follow-up\n"
        "/patients — View open patient notes\n"
        "/patient resolve [name] — Mark as resolved\n\n"
        "📊 *Reports*\n"
        "/stats — Today's activity stats\n"
        "/feedback [message] — Share feedback\n\n"
        "_Kaya natin ito! 💪_",
        parse_mode="Markdown",
    )


async def cmd_clinic(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🦷 *FFC Dental Clinic*\n\n"
        "📍 *Branches*\n"
        "• San Juan (Main) — 146 N. Domingo St., San Juan 1500\n"
        "• Manila\n• Angono\n• Caloocan\n• Pasig\n\n"
        "📞 *Contact*\n"
        "Phone: 0917 801 7583\nEmail: ffcdentalclinic@gmail.com\n\n"
        "🕐 *Schedule*\nOpen: Monday through Sunday\nShift: 8 hours/day\n\n"
        "💰 *Payroll*\nDates: 15th and 30th\nCutoffs: 10th–25th and 26th–10th\n\n"
        "_Patient first, always. 🦷_",
        parse_mode="Markdown",
    )


async def cmd_team(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👥 *FFC Dental Clinic — Team Structure*\n\n"
        "🦷 *Dentist Track*\n"
        "Junior → Senior → Head Dentist → Clinical Director\n"
        "• Junior: ₱33,000–₱41,600/mo + commission\n"
        "• Senior: ₱37,400–₱46,800/mo + commission\n"
        "• Head Dentist: ₱44,000–₱65,000/mo + commission\n\n"
        "🔧 *Dental Assistant Track*\n"
        "JDA → SDA → HDA → Clinical Operations Manager\n"
        "• JDA: ₱15,400–₱18,980/mo\n"
        "• SDA: ₱17,600–₱22,100/mo\n"
        "• HDA: ₱22,000–₱31,200/mo\n\n"
        "🏢 *Front Desk Track*\n"
        "JFDO → SFDO → FDS → Operations Manager\n"
        "• JFDO: ₱15,400–₱19,500/mo\n"
        "• SFDO: ₱17,600–₱22,100/mo\n"
        "• FDS: ₱22,000–₱31,200/mo\n\n"
        "👑 *Core Team*\n"
        "• Ms. Dennice — Asst. Operations Manager\n"
        "• Dr. Migs — Head Dentist\n"
        "• Ms. Trizia — Head Dental Assistant\n"
        "• Ms. Ashley & Ms. Je — Front Desk Supervisors\n"
        "• Ms. Shella & Ms. Gail — Senior Front Desk Officers\n\n"
        "_Growth is a core value — invest in yourself! 💪_",
        parse_mode="Markdown",
    )


async def cmd_sop(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        topics = ", ".join(SOP_KNOWLEDGE_BASE.keys())
        await update.message.reply_text(
            f"📋 *SOP Lookup*\n\nUsage: `/sop [topic]`\n\nAvailable topics:\n`{topics}`\n\nExample: `/sop sterilization`",
            parse_mode="Markdown",
        )
        return
    query = " ".join(context.args).lower()
    result = SOP_KNOWLEDGE_BASE.get(query)
    if not result:
        for key, value in SOP_KNOWLEDGE_BASE.items():
            if query in key or key in query:
                result = value
                break
    if result:
        await update.message.reply_text(result, parse_mode="Markdown")
    else:
        await update.message.reply_text(
            f"Hindi ko pa alam ang SOP for *{query}*.\nCheck with Ms. Dennice, or suggest it so we can add it! 😊\n\nTopics: `{', '.join(SOP_KNOWLEDGE_BASE.keys())}`",
            parse_mode="Markdown",
        )


async def cmd_schedule(update: Update, context: ContextTypes.DEFAULT_TYPE):
    notes = get_recent_shift_notes(3)
    if not notes:
        await update.message.reply_text(
            "📅 Walang shift notes pa for today.\n\nReminder: Check your logbook! Daily huddle tayo every morning bago mag-first patient. 💪",
            parse_mode="Markdown",
        )
        return
    text = "📅 *Recent Shift Notes*\n\n"
    for note in notes:
        text += f"👤 *{note['username']}*"
        if note["branch"]:
            text += f" ({note['branch']})"
        text += f"\n🕐 {note['timestamp']}\n📝 {note['note']}\n\n"
    text += "_Check the logbook for full schedule! 📋_"
    await update.message.reply_text(text, parse_mode="Markdown")


async def cmd_handover(update: Update, context: ContextTypes.DEFAULT_TYPE):
    username = update.message.from_user.username or update.message.from_user.first_name
    if not context.args:
        await update.message.reply_text(
            "📝 Usage:\n• `/handover [notes]` — Log shift\n• `/handover summary` — View last 3",
            parse_mode="Markdown",
        )
        return
    if context.args[0].lower() == "summary":
        await cmd_schedule(update, context)
        return
    note = " ".join(context.args)
    save_shift_note(username, note)
    await update.message.reply_text(
        f"✅ *Shift note logged!*\n\n👤 By: {username}\n📝 {note}\n\nSalamat sa update! Next shift will know. 💪",
        parse_mode="Markdown",
    )


async def cmd_patient(update: Update, context: ContextTypes.DEFAULT_TYPE):
    username = update.message.from_user.username or update.message.from_user.first_name
    if not context.args:
        await update.message.reply_text(
            "🦷 Usage:\n• `/patient [name] [note]`\n• `/patients` — View open notes\n• `/patient resolve [name]`",
            parse_mode="Markdown",
        )
        return
    if context.args[0].lower() == "resolve":
        if len(context.args) < 2:
            await update.message.reply_text("Usage: `/patient resolve [name]`", parse_mode="Markdown")
            return
        patient_name = " ".join(context.args[1:])
        success = resolve_patient_note(patient_name)
        msg = f"✅ Note for *{patient_name}* resolved! Patient first, always. 🦷" if success else f"Hindi ko mahanap ang open note para sa *{patient_name}*. Check /patients."
        await update.message.reply_text(msg, parse_mode="Markdown")
        return
    if len(context.args) < 2:
        await update.message.reply_text("Please include patient name and note.\nExample: `/patient Juan Cruz follow-up on RCT`", parse_mode="Markdown")
        return
    patient_name = " ".join(context.args[:2])
    note = " ".join(context.args[2:]) if len(context.args) > 2 else "Follow-up needed"
    save_patient_note(patient_name, note, username)
    await update.message.reply_text(
        f"✅ *Patient note saved!*\n\n👤 {patient_name}\n📝 {note}\nLogged by: {username}\n\nPatient first, always. 🦷",
        parse_mode="Markdown",
    )


async def cmd_patients(update: Update, context: ContextTypes.DEFAULT_TYPE):
    notes = get_open_patient_notes()
    if not notes:
        await update.message.reply_text("✅ No open patient notes! All follow-ups resolved. Good work, team! 👏", parse_mode="Markdown")
        return
    text = f"🦷 *Open Patient Notes ({len(notes)} total)*\n\n"
    for note in notes:
        text += f"👤 *{note['patient']}*\n📝 {note['note']}\nLogged by: {note['logged_by']} | {note['timestamp']}\n\n"
    text += "_Use `/patient resolve [name]` to mark as done. 🦷_"
    for chunk in chunk_message(text):
        await update.message.reply_text(chunk, parse_mode="Markdown")


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    stats = get_today_stats()
    today = date.today().strftime("%B %d, %Y")
    text = (
        f"📊 *FFC Daily Stats — {today}*\n\n"
        f"💬 Messages logged: {stats.get('messages', 0)}\n"
        f"🎯 Quiz attempts: {stats.get('quiz_attempts', 0)}"
    )
    if stats.get("quiz_attempts", 0) > 0:
        text += f" (avg: {stats.get('quiz_avg', 0)}%)"
    text += (
        f"\n🦷 Patient notes: {stats.get('patient_notes', 0)}\n"
        f"📋 Handovers: {stats.get('handovers', 0)}\n"
        f"💡 Feedback: {stats.get('feedback', 0)}\n\n"
        "_Great work today, team! 💪_"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


async def cmd_feedback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    username = update.message.from_user.username or update.message.from_user.first_name
    if not context.args:
        await update.message.reply_text("Usage: `/feedback [message]`", parse_mode="Markdown")
        return
    save_feedback(username, " ".join(context.args))
    await update.message.reply_text("✅ Feedback received! Salamat! 🙌\nEvery input makes FFC better. 💪", parse_mode="Markdown")

# ==============================================================================
# QUIZ HANDLERS
# ==============================================================================

async def cmd_quiz(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.message.from_user.id
    username = update.message.from_user.username or update.message.from_user.first_name
    topic = random.choice(list(QUIZ_BANK.keys()))
    questions = QUIZ_BANK[topic].copy()
    random.shuffle(questions)
    active_quizzes[user_id] = {"topic": topic, "questions": questions[:5], "current": 0, "score": 0, "username": username}
    await update.message.reply_text(f"🎯 *FFC Training Quiz*\n\nTopic: *{topic}*\n5 questions — Kaya mo yan! 💪", parse_mode="Markdown")
    await send_quiz_question(update, user_id)


async def send_quiz_question(update, user_id):
    quiz = active_quizzes.get(user_id)
    if not quiz:
        return
    q = quiz["questions"][quiz["current"]]
    options_text = "\n".join([f"{'ABCD'[i]}. {opt}" for i, opt in enumerate(q["options"])])
    await update.message.reply_text(
        f"❓ *Question {quiz['current'] + 1} of 5*\n\n{q['question']}\n\n{options_text}\n\n_Reply A, B, C, or D_",
        parse_mode="Markdown",
    )


async def handle_quiz_answer(update, user_id, text):
    quiz = active_quizzes.get(user_id)
    if not quiz:
        return False
    answer = text.strip().upper()
    if answer not in ["A", "B", "C", "D"]:
        return False
    q = quiz["questions"][quiz["current"]]
    answer_index = ord(answer) - ord("A")
    is_correct = answer_index == q["answer"]
    if is_correct:
        quiz["score"] += 1
        feedback = f"✅ *Tama! Excellent!* 🌟\n\n{q['explanation']}"
    else:
        correct = "ABCD"[q["answer"]]
        feedback = f"❌ *Hindi tama.* Tamang sagot: *{correct}. {q['options'][q['answer']]}*\n\n{q['explanation']}\n\n_Kaya mo yan next time! 💪_"
    quiz["current"] += 1
    if quiz["current"] >= 5:
        score = quiz["score"]
        save_quiz_score(user_id, quiz["username"], quiz["topic"], score, 5)
        del active_quizzes[user_id]
        if score >= 4:
            final = f"🌟 *Galing mo! {score}/5!* Outstanding! 👏"
        elif score >= 3:
            final = f"👍 *{score}/5 — Good job!* Kaya mo yan! 💪"
        else:
            final = f"💪 *{score}/5 — Keep going!* Review mo ulit — kaya mo yan! 🦷"
        await update.message.reply_text(f"{feedback}\n\n🎯 *Quiz Complete!*\nFinal Score: *{score}/5*\n\n{final}", parse_mode="Markdown")
    else:
        await update.message.reply_text(feedback, parse_mode="Markdown")
        await send_quiz_question(update, user_id)
    return True

# ==============================================================================
# NATURAL MENTION HANDLER
# ==============================================================================

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    user = update.message.from_user
    user_id = user.id
    username = user.username or user.first_name
    message_text = update.message.text.strip()
    chat_id = update.message.chat_id
    save_message(user_id, username, chat_id, message_text)
    if user_id in active_quizzes:
        handled = await handle_quiz_answer(update, user_id, message_text)
        if handled:
            return
    if "minna" not in message_text.lower():
        return
    if is_rate_limited(user_id):
        return
    if is_duplicate_message(user_id, message_text):
        return
    last_response_time[user_id] = time.time()
    await context.bot.send_chat_action(chat_id=chat_id, action=TGChatAction.TYPING)
    response = await get_ai_response(user_id, username, message_text)
    await send_response(update, response)

# ==============================================================================
# MAIN
# ==============================================================================

def main():
    if not CONFIG["TELEGRAM_BOT_TOKEN"]:
        logger.error("TELEGRAM_BOT_TOKEN not set!")
        raise SystemExit(1)
    if not CONFIG["ANTHROPIC_API_KEY"]:
        logger.error("ANTHROPIC_API_KEY not set!")
        raise SystemExit(1)
    initialize_db()
    application = Application.builder().token(CONFIG["TELEGRAM_BOT_TOKEN"]).build()
    application.add_handler(CommandHandler("start", cmd_start))
    application.add_handler(CommandHandler("help", cmd_help))
    application.add_handler(CommandHandler("clinic", cmd_clinic))
    application.add_handler(CommandHandler("team", cmd_team))
    application.add_handler(CommandHandler("sop", cmd_sop))
    application.add_handler(CommandHandler("schedule", cmd_schedule))
    application.add_handler(CommandHandler("handover", cmd_handover))
    application.add_handler(CommandHandler("patient", cmd_patient))
    application.add_handler(CommandHandler("patients", cmd_patients))
    application.add_handler(CommandHandler("stats", cmd_stats))
    application.add_handler(CommandHandler("feedback", cmd_feedback))
    application.add_handler(CommandHandler("quiz", cmd_quiz))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    logger.info("🦷 Minna is starting up... Patient first, always!")
    application.run_polling(allowed_updates=["message"])


if __name__ == "__main__":
    main()
