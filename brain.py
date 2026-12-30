from skills.youtube import open_youtube
from skills.google import google_search
from skills.apps import open_chrome, open_code
from voice import speak
from datetime import datetime
from chatgpt_brain import ask_ai


def process_command(command):

    if "youtube" in command:
        open_youtube()

    elif "chrome" in command:
        open_chrome()

    elif "code" in command:
        open_code()

    elif "time" in command:
        now = datetime.now().strftime("%H:%M")
        speak(f"The time is {now}")

    elif "search" in command:
        query = command.replace("search", "")
        google_search(query)

    else:
        # ChatGPT brain
        reply = ask_ai(command)
        speak(reply)