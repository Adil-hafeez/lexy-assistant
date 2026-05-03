# Lexy - AI Chatbot

*Developed an intelligent chatbot capable of understanding and responding to natural language queries. Integrated with websites and apps to assist users with tasks like FAQs, bookings, and real-time guidance using NLP models.*

Lexy is an advanced, fully interactive AI chatbot with a premium "Antigravity" style UI.

## Features
- **Modern UI**: Sleek dark mode with glassmorphism, responsive design, and smooth CSS animations.
- **Interactive Background**: A dynamic HTML5 `<canvas>` particle background that reacts to the mouse pointer.
- **Voice Input**: Talk directly to Lexy using the built-in Web Speech API microphone integration.
- **Voice Output**: Lexy can read her responses aloud using the browser's Text-to-Speech engine.
- **Powered by Google Gemini**: The backend connects to the blazing fast and intelligent `gemini-2.5-flash` model via the official `google-genai` SDK.

## How to Run Locally
1. Make sure you have Python installed.
2. Install the required dependencies: `pip install flask flask-cors google-genai`
3. Start the backend server: `python app.py`
4. Open `index.html` in your favorite web browser!

## Built With
- **Frontend**: HTML5, Vanilla JavaScript, CSS3
- **Backend**: Python, Flask, Google GenAI SDK
