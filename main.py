from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from supabase import create_client, Client
from datetime import datetime, timezone
from fastapi.responses import FileResponse
import math
import requests
app = FastAPI()

# Initialize Supabase (Replace with your actual URL and Key)
TELEGRAM_TOKEN = "8639634028:AAGysY8qn6AJlBlzcb9AwD3aSjl8zIBKsZo"
SUPABASE_URL = "https://cdowwazcsxpgnqpdjtgy.supabase.co"
SUPABASE_KEY = "sb_publishable_czAyiDGal6Ubotl_Q_w89w_u4GAWIk8"
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

# --- THE GEOMETRY ENGINE ---
def calculate_distance_meters(lat1, lon1, lat2, lon2):
    R = 6371000  # Radius of Earth in meters
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = math.sin(delta_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c  # Returns distance in meters

# --- THE DATA PAYLOAD MODEL ---
class CheckInPayload(BaseModel):
    telegram_id: int
    session_id: str
    student_lat: float
    student_lng: float
    device_uuid: str
# --- THE FRONTEND SERVER ---
@app.get("/")
async def serve_frontend():
    return FileResponse("index.html")
# --- THE ZERO-INPUT CHECK-IN ENDPOINT ---
@app.post("/api/check-in")
async def process_attendance(payload: CheckInPayload):
    
    # 1. IDENTIFY THE STUDENT
    student_res = supabase.table("profiles").select("id, matric_no").eq("telegram_id", payload.telegram_id).execute()
    if not student_res.data:
        raise HTTPException(status_code=404, detail="Unregistered Telegram Account.")
    student_id = student_res.data[0]['id']

    # 2. FETCH THE LIVE LECTURE SESSION
    session_res = supabase.table("sessions").select("*").eq("id", payload.session_id).eq("is_active", True).execute()
    if not session_res.data:
        raise HTTPException(status_code=400, detail="No active class session found.")
    session = session_res.data[0]

    # 3. THE GEO-FENCE WALL (50 Meter Radius)
    distance = calculate_distance_meters(
        session['hall_lat'], session['hall_lng'], 
        payload.student_lat, payload.student_lng
    )
    if distance > 50:
        raise HTTPException(status_code=403, detail=f"Location Failed: You are {int(distance)} meters away from the hall.")

    # 4. THE TIME-DECAY ALGORITHM (15-Min Grace Period)
    start_time = datetime.fromisoformat(session['start_time'].replace("Z", "+00:00"))
    current_time = datetime.now(timezone.utc)
    time_diff_minutes = (current_time - start_time).total_seconds() / 60

    if time_diff_minutes <= 15:
        attendance_status = "Present"
    elif time_diff_minutes <= 45:
        attendance_status = "Late"
    else:
        raise HTTPException(status_code=403, detail="Check-in closed. You are over 45 minutes late.")

    # 5. THE LEDGER WRITE (Hardware Locked)
    try:
        supabase.table("attendance_logs").insert({
            "session_id": payload.session_id,
            "student_id": student_id,
            "status": attendance_status,
            "device_used": payload.device_uuid
        }).execute()
    except Exception as e:
        # If it fails, it means the UNIQUE constraint caught them (already signed in or hardware swap)
        raise HTTPException(status_code=400, detail="Hardware or Duplicate Signature detected.")

    return {"status": "success", "mark": attendance_status, "distance_meters": int(distance)}
# --- TELEGRAM WEBHOOK (Listens to the Bot) ---
@app.post("/webhook")
async def telegram_webhook(request: Request):
    data = await request.json()
    
    # Check if we got a text message
    if "message" in data and "text" in data["message"]:
        chat_id = data["message"]["chat"]["id"]
        text = data["message"]["text"]
        
        # If the student types /start, we send them the Mini-App button!
        if text == "/start":
            url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
            
            # Note: Replace YOUR_RENDER_URL with your actual Render link
            payload = {
                "chat_id": chat_id,
                "text": "Welcome to the FUOYE GST 101 Ledger.\n\nMake sure you are in the lecture hall, then tap the button below to sign in.",
                "reply_markup": {
                    "inline_keyboard": [[
                        {
                            "text": "📍 Open Ledger",
                            "web_app": {"url": "YOUR_RENDER_URL_HERE"} 
                        }
                    ]]
                }
            }
            # Fire the message back to Telegram
            requests.post(url, json=payload)
            
    return {"status": "ok"}
