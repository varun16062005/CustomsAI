"""
CustomsAI Backend — FastAPI + OpenRouter + Tesseract OCR
DP World × BITS Pilani Hackathon
"""

from fastapi import FastAPI, UploadFile, File, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from typing import Optional, List
import httpx
import pytesseract
from PIL import Image
import fitz  # PyMuPDF
import io
import json
import re
import math
import os
import time
from datetime import datetime

# ─── Config ─────────────────────────────────────────────────────────────────
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY", "")
MODEL = os.getenv("MODEL", "anthropic/claude-3-haiku")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

app = FastAPI(
    title="CustomsAI API",
    description="Intelligent Customs Clearance & Fraud Detection System",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

security = HTTPBearer(auto_error=False)

# In-memory store (use MongoDB in production)
shipments_db = {}
alerts_db = []

# ─── Models ─────────────────────────────────────────────────────────────────
class ChatRequest(BaseModel):
    message: str
    shipment_id: Optional[str] = None
    history: Optional[List[dict]] = []

class CarbonRequest(BaseModel):
    weight_kg: float
    distance_km: float
    mode: str  # ocean | air | rail | road

class ComplianceRequest(BaseModel):
    origin_country: str
    dest_country: str
    hs_code: str
    value_usd: float

# ─── OCR ────────────────────────────────────────────────────────────────────
def extract_text_from_pdf(file_bytes: bytes) -> str:
    """Extract text from PDF using PyMuPDF + Tesseract fallback"""
    text = ""
    try:
        doc = fitz.open(stream=file_bytes, filetype="pdf")
        for page in doc:
            page_text = page.get_text()
            if page_text.strip():
                text += page_text + "\n"
            else:
                # Scanned PDF — use OCR
                pix = page.get_pixmap(dpi=300)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                text += pytesseract.image_to_string(img) + "\n"
    except Exception as e:
        text = f"[OCR Error: {str(e)}]"
    return text.strip()

def extract_text_from_image(file_bytes: bytes) -> str:
    """Extract text from image using Tesseract"""
    try:
        img = Image.open(io.BytesIO(file_bytes))
        text = pytesseract.image_to_string(img, config='--psm 6')
        return text.strip()
    except Exception as e:
        return f"[OCR Error: {str(e)}]"

# ─── AI Analysis ────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """You are CustomsAI, an expert customs clearance and fraud detection system.
Analyze shipping documents and respond ONLY with valid JSON in this exact schema:
{
  "summary": "2-3 sentence summary of the document",
  "extracted_fields": {
    "shipper": "...",
    "consignee": "...",
    "invoice_number": "...",
    "declared_value_usd": 0.0,
    "hs_code": "...",
    "description": "...",
    "quantity": "...",
    "origin_country": "...",
    "destination_country": "...",
    "incoterms": "..."
  },
  "anomalies": [
    {
      "type": "hs_code_mismatch|undervaluation|missing_docs|seller_fraud|weight_discrepancy|other",
      "severity": "high|medium|low",
      "title": "Short title",
      "description": "Detailed explanation",
      "auto_fix": "Suggested corrective action"
    }
  ],
  "risk_score": 0,
  "risk_level": "low|medium|high",
  "compliance_notes": "Brief compliance observations",
  "recommended_action": "approve|review|flag|reject"
}
Risk score 0-100. Be specific and accurate. If a value seems undervalued, calculate the estimated market rate."""

async def analyze_with_ai(ocr_text: str, doc_type: str = "commercial invoice") -> dict:
    """Send OCR text to OpenRouter for AI analysis"""
    if not OPENROUTER_API_KEY:
        # Return mock data if no API key configured
        return get_mock_analysis(ocr_text)

    prompt = f"""Analyze this {doc_type} document extracted via OCR:

---
{ocr_text}
---

Detect all anomalies, compute risk score, and return JSON only."""

    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            OPENROUTER_URL,
            headers={
                "Authorization": f"Bearer {OPENROUTER_API_KEY}",
                "HTTP-Referer": "https://customsai.demo",
                "X-Title": "CustomsAI"
            },
            json={
                "model": MODEL,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt}
                ],
                "max_tokens": 1500,
                "temperature": 0.1
            }
        )
        data = response.json()
        content = data["choices"][0]["message"]["content"]
        # Clean up markdown fences if present
        content = re.sub(r'```json\n?|```\n?', '', content).strip()
        return json.loads(content)

def get_mock_analysis(ocr_text: str) -> dict:
    """Mock analysis when no API key is provided"""
    text_lower = ocr_text.lower()
    # Heuristic risk scoring
    risk = 20
    anomalies = []
    if "8471" in ocr_text and "machine" in text_lower:
        risk += 40
        anomalies.append({
            "type": "hs_code_mismatch",
            "severity": "high",
            "title": "HS Code Mismatch",
            "description": "HS code 8471.30 (computers) does not match declared goods description.",
            "auto_fix": "Correct to HS 8479.89 for industrial machinery"
        })
    if risk < 30:
        level = "low"
    elif risk < 60:
        level = "medium"
    else:
        level = "high"
    return {
        "summary": f"Document analyzed. Risk indicators {'detected' if anomalies else 'minimal'}.",
        "extracted_fields": {
            "shipper": "Extracted from document",
            "consignee": "Extracted from document",
            "invoice_number": "See document",
            "declared_value_usd": 0.0,
            "hs_code": "See document",
            "description": "Extracted goods",
            "quantity": "See document",
            "origin_country": "Unknown",
            "destination_country": "Unknown",
            "incoterms": "FOB"
        },
        "anomalies": anomalies,
        "risk_score": risk,
        "risk_level": level,
        "compliance_notes": "Connect API key for full analysis.",
        "recommended_action": "review"
    }

# ─── Carbon Calculation ──────────────────────────────────────────────────────
EMISSION_FACTORS = {
    "ocean": 0.016,   # kg CO2 per tonne-km
    "air": 0.602,
    "rail": 0.028,
    "road": 0.096
}

def calc_carbon(weight_kg: float, distance_km: float, mode: str) -> dict:
    ef = EMISSION_FACTORS.get(mode.lower(), 0.016)
    co2_kg = weight_kg * distance_km * ef / 1000
    co2_tonnes = co2_kg / 1000
    # Compare modes
    alternatives = {
        m: round(weight_kg * distance_km * f / 1000000, 3)
        for m, f in EMISSION_FACTORS.items()
        if m != mode.lower()
    }
    best_alt = min(alternatives, key=alternatives.get)
    saving = round(co2_tonnes - alternatives[best_alt], 3)
    return {
        "co2_tonnes": round(co2_tonnes, 3),
        "co2_kg": round(co2_kg, 1),
        "mode": mode,
        "weight_kg": weight_kg,
        "distance_km": distance_km,
        "alternatives": alternatives,
        "best_alternative": best_alt,
        "potential_saving_tonnes": max(saving, 0),
        "carbon_credits_earned": int(co2_tonnes * 10)
    }

# ─── Compliance Rules ────────────────────────────────────────────────────────
COMPLIANCE_RULES = {
    "IN": {  # India destination
        "required_docs": ["Commercial Invoice", "Packing List", "Bill of Lading", "Certificate of Origin"],
        "special_rules": {
            "electronics": "BIS certification mandatory for electronics > $100",
            "food": "FSSAI license required",
            "chemicals": "CPCB NOC required",
            "pharma": "CDSCO import license required"
        },
        "duty_thresholds": {"de_minimis": 0, "basic_customs_duty": 10.0, "igst": 18.0}
    },
    "AE": {
        "required_docs": ["Commercial Invoice", "Packing List", "Bill of Lading", "Certificate of Origin"],
        "special_rules": {"alcohol": "Strictly prohibited", "pork": "Restricted"},
        "duty_thresholds": {"de_minimis": 0, "customs_duty": 5.0}
    },
    "US": {
        "required_docs": ["Commercial Invoice", "Packing List", "Customs Entry"],
        "special_rules": {"de_minimis": 800},
        "duty_thresholds": {"de_minimis": 800}
    }
}

def check_compliance(origin: str, dest: str, hs_code: str, value_usd: float) -> dict:
    rules = COMPLIANCE_RULES.get(dest.upper(), {})
    issues = []
    required = rules.get("required_docs", [])
    estimated_duty = 0
    thresholds = rules.get("duty_thresholds", {})
    bcd = thresholds.get("basic_customs_duty", thresholds.get("customs_duty", 0))
    estimated_duty = value_usd * bcd / 100

    return {
        "origin": origin,
        "destination": dest,
        "hs_code": hs_code,
        "required_documents": required,
        "estimated_duty_usd": round(estimated_duty, 2),
        "special_requirements": rules.get("special_rules", {}),
        "compliance_issues": issues,
        "overall_status": "compliant" if not issues else "non_compliant"
    }

# ─── Delay Prediction ────────────────────────────────────────────────────────
def predict_delay(shipment_data: dict) -> dict:
    base_days = 2
    delay_factors = []
    score = shipment_data.get("risk_score", 0)
    
    if score >= 70:
        base_days += 3
        delay_factors.append({"factor": "High fraud risk", "added_days": 3})
    elif score >= 40:
        base_days += 1
        delay_factors.append({"factor": "Medium risk", "added_days": 1})

    anomaly_count = len(shipment_data.get("anomalies", []))
    if anomaly_count > 2:
        base_days += 2
        delay_factors.append({"factor": f"{anomaly_count} anomalies detected", "added_days": 2})

    return {
        "estimated_clearance_days": base_days,
        "confidence": 0.82,
        "delay_factors": delay_factors,
        "recommendation": "Prioritize document completion to reduce delays"
    }

# ─── Routes ─────────────────────────────────────────────────────────────────
@app.get("/")
async def root():
    return {"status": "online", "service": "CustomsAI API", "version": "1.0.0"}

@app.get("/health")
async def health():
    return {"status": "healthy", "timestamp": datetime.utcnow().isoformat(), "api_key_configured": bool(OPENROUTER_API_KEY)}

@app.post("/api/analyze")
async def analyze_document(file: UploadFile = File(...)):
    """Main endpoint: OCR + AI analysis of uploaded document"""
    start = time.time()
    
    # Validate file
    allowed = ["application/pdf", "image/png", "image/jpeg", "image/tiff"]
    if file.content_type not in allowed:
        raise HTTPException(400, f"Unsupported file type: {file.content_type}")
    
    content = await file.read()
    
    # OCR
    if file.content_type == "application/pdf":
        ocr_text = extract_text_from_pdf(content)
    else:
        ocr_text = extract_text_from_image(content)
    
    if not ocr_text or len(ocr_text) < 20:
        raise HTTPException(422, "Could not extract text from document. Ensure document is readable.")
    
    # AI Analysis
    analysis = await analyze_with_ai(ocr_text, file.filename)
    
    # Add metadata
    shipment_id = f"SHP-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    result = {
        "shipment_id": shipment_id,
        "filename": file.filename,
        "ocr_text": ocr_text,
        "processing_time_ms": round((time.time() - start) * 1000),
        "timestamp": datetime.utcnow().isoformat(),
        **analysis
    }
    
    # Delay prediction
    result["delay_prediction"] = predict_delay(analysis)
    
    # Store
    shipments_db[shipment_id] = result
    
    # Auto-generate alert for high risk
    if analysis.get("risk_level") == "high":
        alerts_db.append({
            "id": f"ALT-{len(alerts_db)+1}",
            "shipment_id": shipment_id,
            "severity": "critical",
            "message": f"High risk shipment detected: {shipment_id} (score: {analysis.get('risk_score')})",
            "timestamp": datetime.utcnow().isoformat()
        })
    
    return result

@app.post("/api/chat")
async def chat(req: ChatRequest):
    """AI chatbot endpoint"""
    if not OPENROUTER_API_KEY:
        # Demo responses
        demo_responses = {
            "risk": "This shipment has HIGH RISK (score 78/100). Three anomalies detected: HS code mismatch, undervaluation, and invalid seller TIN.",
            "summar": "Commercial invoice from Shenzhen Electronics Ltd to Bharat Imports. Declares 500 units at $49/unit — 72% below market rate.",
            "anomal": "3 anomalies: 1) HS code mismatch (8471.30 vs correct 8479.89), 2) Undervaluation by 72%, 3) Invalid Chinese TIN format.",
        }
        msg = req.message.lower()
        for k, v in demo_responses.items():
            if k in msg:
                return {"response": v, "model": "demo"}
        return {"response": f"CustomsAI is analyzing your query: '{req.message}'. Connect an API key for full AI responses.", "model": "demo"}

    context = ""
    if req.shipment_id and req.shipment_id in shipments_db:
        s = shipments_db[req.shipment_id]
        context = f"\nCurrent shipment context:\nID: {s['shipment_id']}\nRisk: {s['risk_level']} ({s['risk_score']}/100)\nSummary: {s['summary']}"

    messages = [{"role": "system", "content": f"You are CustomsAI, an expert customs and trade compliance assistant. Be concise and actionable.{context}"}]
    for h in (req.history or []):
        messages.append(h)
    messages.append({"role": "user", "content": req.message})

    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(
            OPENROUTER_URL,
            headers={"Authorization": f"Bearer {OPENROUTER_API_KEY}", "X-Title": "CustomsAI"},
            json={"model": MODEL, "messages": messages, "max_tokens": 500}
        )
        data = resp.json()
        return {
            "response": data["choices"][0]["message"]["content"],
            "model": data.get("model", MODEL)
        }

@app.post("/api/carbon")
async def carbon_footprint(req: CarbonRequest):
    """Calculate carbon footprint"""
    return calc_carbon(req.weight_kg, req.distance_km, req.mode)

@app.post("/api/compliance")
async def compliance_check(req: ComplianceRequest):
    """Multi-country compliance check"""
    return check_compliance(req.origin_country, req.dest_country, req.hs_code, req.value_usd)

@app.get("/api/shipments")
async def list_shipments():
    """List all analyzed shipments"""
    return {"shipments": list(shipments_db.values()), "total": len(shipments_db)}

@app.get("/api/shipments/{shipment_id}")
async def get_shipment(shipment_id: str):
    if shipment_id not in shipments_db:
        raise HTTPException(404, "Shipment not found")
    return shipments_db[shipment_id]

@app.get("/api/alerts")
async def get_alerts():
    return {"alerts": alerts_db, "total": len(alerts_db)}

@app.get("/api/stats")
async def get_stats():
    total = len(shipments_db)
    risk_counts = {"low": 0, "medium": 0, "high": 0}
    for s in shipments_db.values():
        level = s.get("risk_level", "low")
        risk_counts[level] = risk_counts.get(level, 0) + 1
    return {
        "total_shipments": total,
        "risk_breakdown": risk_counts,
        "alerts_count": len(alerts_db),
        "avg_risk_score": sum(s.get("risk_score", 0) for s in shipments_db.values()) / max(total, 1)
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000, reload=True)
