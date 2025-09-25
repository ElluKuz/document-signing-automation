# Document Signing Automation System

**Document Signing Automation System** is a workflow-driven platform for managing the full lifecycle of corporate document approvals and electronic signatures.  

It integrates with PandaDoc, Zapier, and Selenium automation to streamline the preparation, approval, and signing of legal and financial documents.  
The system processes **1,200+ documents per month** across multiple organizational roles.

---

## 🔑 Key Capabilities
- **Automated E-Signature Workflows**  
  End-to-end approval chain: initiator → operational director → finance → founders.  

- **Role-Based Approvals**  
  Role-specific menus and commands:  
  - `/oper` — operational approvals  
  - `/fin_menu` — finance approvals/rejections  
  - `/founder_mine` — founder signing queue  
  - `/pending` — pending requests overview with reminders  

- **Zapier Integration**  
  External systems can automatically create document requests via a REST webhook.  

- **PandaDoc Integration (via Selenium)**  
  Automated digital signatures applied directly in PandaDoc through controlled ChromeDriver sessions.  

- **Audit Trail & Reporting**  
  SQLite database for requests (`doc_requests`) and users (`team`), with CSV/Excel exports.  

- **Reminders & Escalations**  
  Automatic Telegram notifications when requests are pending too long or threshold levels are exceeded.  

---

## ⚙️ Technology Stack
- **Python 3.12**  
- **Flask** — REST endpoints (Zapier webhook)  
- **python-telegram-bot v20** — multi-role approval bot  
- **SQLite** — lightweight persistent storage  
- **Selenium + Chrome WebDriver** — PandaDoc automation  
- **Zapier** — inbound integration  

---

---

## 📈 Business Impact
- Processes **1,200+ documents monthly** (contracts, booking agreements, payment confirmations).  
- Reduces manual effort with automated e-signature workflows.  
- Provides a **clear audit trail** of approvals, rejections, and comments.  
- Ensures **timely decisions** with automated reminders and escalation logic.  

---

## 🚀 Getting Started

### Prerequisites
- Python 3.12+  
- Chrome + ChromeDriver (managed via `webdriver-manager`)  
- Virtual environment or Docker  


---

## 📂 Repository Structure
document-signing-automation/
├── For_Zapier_WebHook.py      # Flask endpoint for Zapier
├── sign_bot/
│   ├── signingbot.py          # Main Telegram bot + Flask
│   ├── doc_checker.py         # Poll DB + auto-assign requests
│   ├── stages/                # Approval stages (oper, fin, founder, reminders)
│   └── logs/                  # Bot logs (ignored in repo)
├── sign_doc.py                # Selenium-based PandaDoc signing
├── data/                      # SQLite DB + CSV exports
├── app/schema.sql             # Database schema
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md

---

## 🔒 Security

This repository is a sanitized demo version.
All production secrets, tokens, and signature files are excluded or replaced with placeholders.