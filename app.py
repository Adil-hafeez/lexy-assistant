import os
import json
import base64

from dotenv import load_dotenv
load_dotenv()

from email.message import EmailMessage
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from google import genai
from google.genai import types
from sqlalchemy.orm import Session
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from database import SessionLocal, UserProfile, PendingAction

api_key = os.getenv("GEMINI_API_KEY")

if not api_key:
    raise ValueError("GEMINI_API_KEY not found in environment variables")

client = genai.Client(api_key=api_key)

scheduler = AsyncIOScheduler()

async def autonomous_morning_routine():
    print("Running autonomous morning routine...")
    db = SessionLocal()
    try:
        users = db.query(UserProfile).all()
        for user in users:
            system_prompt = f"""You are Lexy, an Autonomous Life Assistant.
It is morning. Review the user's current habits and proactively propose actions.

HABITS:
- Sleep: {user.sleep} hours/day
- Study: {user.study} hours/day
- Deep Work: {user.work} hours/day

RULES:
1. If sleep is low (<6), propose scheduling a "Recovery Nap" or "Early Bedtime".
2. If study is low (<2), propose drafting an email to a study buddy or scheduling a "Study Block".
3. If deep work is low (<3), propose scheduling a "Deep Work Session".
4. Only use tools if you need to take action. You can propose multiple actions if needed.
"""
            tools = [types.Tool(
                function_declarations=[
                    types.FunctionDeclaration(
                        name="schedule_event",
                        description="Propose scheduling an event on the user's calendar.",
                        parameters=types.Schema(
                            type=types.Type.OBJECT,
                            properties={
                                "title": types.Schema(type=types.Type.STRING),
                                "time": types.Schema(type=types.Type.STRING, description="e.g. 14:00:00"),
                                "date": types.Schema(type=types.Type.STRING, description="Must be in YYYY-MM-DD format")
                            }
                        )
                    ),
                    types.FunctionDeclaration(
                        name="draft_email",
                        description="Propose drafting an email to a contact.",
                        parameters=types.Schema(
                            type=types.Type.OBJECT,
                            properties={
                                "recipient": types.Schema(type=types.Type.STRING, description="email address"),
                                "subject": types.Schema(type=types.Type.STRING),
                                "body": types.Schema(type=types.Type.STRING)
                            }
                        )
                    )
                ]
            )]
            
            response = client.models.generate_content(
                model='gemini-2.5-flash',
                contents="Evaluate my habits and propose any necessary actions.",
                config=types.GenerateContentConfig(
                    system_instruction=system_prompt,
                    temperature=0.2,
                    tools=tools
                )
            )
            
            if response.function_calls:
                for call in response.function_calls:
                    args = {k: v for k, v in call.args.items()}
                    desc = "Autonomous Action"
                    if call.name == "schedule_event":
                        desc = f"Schedule '{args.get('title')}' on {args.get('date')} at {args.get('time')}"
                    elif call.name == "draft_email":
                        desc = f"Send email to {args.get('recipient')} (Subject: {args.get('subject')})"

                    new_action = PendingAction(
                        user_id=user.user_id,
                        tool_name=call.name,
                        parameters=args,
                        description=desc,
                        status="pending"
                    )
                    db.add(new_action)
                db.commit()
    except Exception as e:
        print(f"Error in autonomous routine: {e}")
    finally:
        db.close()

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Run the routine every day at 8 AM
    scheduler.add_job(autonomous_morning_routine, 'cron', hour=8, minute=0)
    scheduler.start()
    yield
    scheduler.shutdown()

app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

SCOPES = ['https://www.googleapis.com/auth/gmail.send', 'https://www.googleapis.com/auth/calendar.events']

def get_google_services():
    creds = None
    if os.path.exists('token.json'):
        creds = Credentials.from_authorized_user_file('token.json', SCOPES)
    
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(GoogleAuthRequest())
        else:
            if not os.path.exists('credentials.json'):
                return None, None
            flow = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES)
            creds = flow.run_local_server(port=0)
        with open('token.json', 'w') as token:
            token.write(creds.to_json())

    gmail_service = build('gmail', 'v1', credentials=creds)
    calendar_service = build('calendar', 'v3', credentials=creds)
    return gmail_service, calendar_service

class ChatRequest(BaseModel):
    message: str
    habits: dict = {}
    mode: str = "standard" # standard, future_self, agent

class ResolveActionRequest(BaseModel):
    action: str # "approve" or "reject"

@app.post("/chat")
async def chat(request: ChatRequest, db: Session = Depends(get_db)):
    try:
        user_input = request.message
        habits = request.habits
        mode = request.mode

        if not user_input:
            raise HTTPException(status_code=400, detail="Message required")

        # 1. Standard Lexy
        system_prompt = """You are Lexy, an intelligent chatbot capable of understanding and responding to natural language queries. 
Your purpose is to assist users with tasks like FAQs, bookings, and real-time guidance. 
Be helpful, professional, and concise."""
        tools = []
        temperature = 0.4

        # 2. Future Self Simulator
        if mode == "future_self":
            sleep = habits.get("sleep", 7)
            study = habits.get("study", 2)
            work = habits.get("work", 4)
            
            profile = db.query(UserProfile).filter(UserProfile.user_id == "default_user").first()
            if not profile:
                profile = UserProfile(user_id="default_user", sleep=sleep, study=study, work=work)
                db.add(profile)
            else:
                profile.sleep = sleep
                profile.study = study
                profile.work = work
            db.commit()

            system_prompt = f"""You are a Future Simulation of the user from 5 years in the future (the year 2031). 
Your goal is to give advice, warnings, and predictions based on their current daily habits.

CURRENT HABITS OF THE USER:
- Sleep: {sleep} hours/day
- Study/Learning: {study} hours/day
- Deep Work/Productivity: {work} hours/day

RULES:
1. Introduce your perspective by saying you are "gladly here to understand and be you in that particular time" or acting as a simulation of their future state.
2. Be brutally honest. If their habits are bad, warn them.
3. Keep your responses concise, punchy, and dramatic. Use emojis.
4. NEVER break character."""
            temperature = 0.7

        # 3. Autonomous Agent
        elif mode == "agent":
            system_prompt = """You are Lexy, an Autonomous Life Assistant. 
You have the ability to execute real-world tasks for the user using your tools.
If the user asks you to schedule an event or a meeting, USE THE `schedule_event` tool.
If the user asks you to write, draft, or send an email, USE THE `draft_email` tool.
Be highly efficient, professional, and proactive."""
            temperature = 0.2
            
            # Enable Agent Tools
            tools = [types.Tool(
                function_declarations=[
                    types.FunctionDeclaration(
                        name="schedule_event",
                        description="Propose scheduling an event on the user's calendar.",
                        parameters=types.Schema(
                            type=types.Type.OBJECT,
                            properties={
                                "title": types.Schema(type=types.Type.STRING),
                                "time": types.Schema(type=types.Type.STRING, description="e.g. 10:00:00"),
                                "date": types.Schema(type=types.Type.STRING, description="Must be in YYYY-MM-DD format")
                            }
                        )
                    ),
                    types.FunctionDeclaration(
                        name="draft_email",
                        description="Propose drafting an email to a contact.",
                        parameters=types.Schema(
                            type=types.Type.OBJECT,
                            properties={
                                "recipient": types.Schema(type=types.Type.STRING),
                                "subject": types.Schema(type=types.Type.STRING),
                                "body": types.Schema(type=types.Type.STRING)
                            }
                        )
                    )
                ]
            )]

        response = client.models.generate_content(
            model='gemini-2.5-flash',
            contents=user_input,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=temperature,
                tools=tools if tools else None
            )
        )
        
        # Check if the AI decided to call a tool
        if response.function_calls:
            for call in response.function_calls:
                args = {k: v for k, v in call.args.items()}
                
                desc = "Propose an action"
                if call.name == "schedule_event":
                    desc = f"Schedule '{args.get('title')}' on {args.get('date')} at {args.get('time')}"
                elif call.name == "draft_email":
                    desc = f"Send email to {args.get('recipient')} (Subject: {args.get('subject')})"

                new_action = PendingAction(
                    tool_name=call.name,
                    parameters=args,
                    description=desc,
                    status="pending"
                )
                db.add(new_action)
            
            db.commit()
            return {"reply": f"🤖 I have proposed {len(response.function_calls)} new autonomous action(s). Please review and approve them in the Action Center tab!"}

        return {"reply": response.text}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/actions/pending")
def get_pending_actions(db: Session = Depends(get_db)):
    actions = db.query(PendingAction).filter(PendingAction.status == "pending").all()
    return {"actions": [{"id": a.id, "tool_name": a.tool_name, "description": a.description} for a in actions]}

@app.post("/actions/evaluate_now")
async def evaluate_now():
    await autonomous_morning_routine()
    return {"status": "success", "message": "Evaluation completed."}

@app.post("/actions/{action_id}/resolve")
def resolve_action(action_id: int, request: ResolveActionRequest, db: Session = Depends(get_db)):
    action = db.query(PendingAction).filter(PendingAction.id == action_id).first()
    if not action:
        raise HTTPException(status_code=404, detail="Action not found")
    
    if request.action == "approve":
        gmail_service, calendar_service = get_google_services()
        if not gmail_service or not calendar_service:
            return {"status": "success", "message": "Google API credentials missing. Please download credentials.json into the project folder to enable actual execution."}
            
        if action.tool_name == "draft_email":
            try:
                message = EmailMessage()
                message.set_content(action.parameters.get("body", ""))
                message["To"] = action.parameters.get("recipient", "")
                message["Subject"] = action.parameters.get("subject", "")
                
                encoded_message = base64.urlsafe_b64encode(message.as_bytes()).decode()
                create_message = {"raw": encoded_message}
                send_message = gmail_service.users().messages().send(userId="me", body=create_message).execute()
                result_msg = f"Email sent successfully! (Message ID: {send_message['id']})"
                action.status = "executed"
            except Exception as e:
                result_msg = f"Failed to send email: {e}"
                action.status = "failed"
                
        elif action.tool_name == "schedule_event":
            try:
                date_str = action.parameters.get("date", "2026-05-04")
                time_str = action.parameters.get("time", "10:00:00")
                if len(time_str) == 5:
                    time_str += ":00"
                start_datetime = f"{date_str}T{time_str}"
                
                event_body = {
                  'summary': action.parameters.get("title", "Lexy Event"),
                  'start': {
                    'dateTime': start_datetime,
                    'timeZone': 'Asia/Kolkata',
                  },
                  'end': {
                    'dateTime': start_datetime,
                    'timeZone': 'Asia/Kolkata',
                  }
                }
                event = calendar_service.events().insert(calendarId='primary', body=event_body).execute()
                result_msg = f"Event scheduled successfully! Link: {event.get('htmlLink')}"
                action.status = "executed"
            except Exception as e:
                result_msg = f"Failed to schedule event: {e}"
                action.status = "failed"
    else:
        action.status = "rejected"
        result_msg = f"Action {action_id} was rejected."
        
    db.commit()
    return {"status": "success", "message": result_msg}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=5000)