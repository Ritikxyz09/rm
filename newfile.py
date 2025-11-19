# bot.py
import asyncio
import os
import subprocess
import threading
import time
from typing import Dict, List

from aiogram import Bot, Dispatcher, F
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import Command

# -----------------------------
#  CONFIG
# -----------------------------
TOKEN = "8378815591:AAF-zXqGGyXgiOQa9vhHWnoHYAsjnHPTMqE"   # <-- अपने bot token डालें
OWNER_ID = 6437994839        # <-- अपना Telegram user id डालें

COMMAND_FILE = "commands.txt"
DOWNLOAD_FOLDER = "downloads"
AUTO_KILL_SECONDS = 300  # 5 minutes

# -----------------------------
#  GLOBALS
# -----------------------------
bot = Bot(token=TOKEN)
dp = Dispatcher()

# For each user id: store subprocess, stdin, buffers and reader threads
running_processes: Dict[int, subprocess.Popen] = {}
process_inputs: Dict[int, subprocess.Popen] = {}
stdout_buffers: Dict[int, List[str]] = {}
stderr_buffers: Dict[int, List[str]] = {}
reader_threads: Dict[int, Dict[str, threading.Thread]] = {}
reader_stop_flags: Dict[int, threading.Event] = {}


# ----------------------------------------------------------
# UTIL: auto install missing libs (keeps from crashing)
# ----------------------------------------------------------
async def auto_install_missing_lib(error_text: str) -> str:
    lines = error_text.lower().split("\n")
    missing = []

    for line in lines:
        if "no module named" in line:
            try:
                lib = line.split("named")[-1].replace("'", "").strip()
                if lib:
                    missing.append(lib)
            except:
                pass

    output = ""
    for lib in missing:
        result = subprocess.run(
            f"pip install {lib}",
            shell=True,
            capture_output=True,
            text=True
        )
        output += f"\n📦 Installing {lib}:\n" + result.stdout + result.stderr

    if not missing:
        return "No missing libraries found."

    return output


# ----------------------------------------------------------
# LOAD COMMANDS
# ----------------------------------------------------------
def load_commands():
    if not os.path.exists(COMMAND_FILE):
        return []
    with open(COMMAND_FILE, "r", encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]


# ----------------------------------------------------------
# MAIN MENU
# ----------------------------------------------------------
def main_menu():
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="▶️ Run Python File", callback_data="run_py")],
        [InlineKeyboardButton(text="💻 Send Python Command (/r)", callback_data="send_r")],
        [InlineKeyboardButton(text="🛑 Kill My Python", callback_data="kill_my")],
        [InlineKeyboardButton(text="🔥 Kill All (Owner)", callback_data="kill_all")],
        [InlineKeyboardButton(text="📜 Commands List", callback_data="cmds")],
        [InlineKeyboardButton(text="🆘 Help Menu", callback_data="help")]
    ])
    return kb


# ----------------------------------------------------------
# Reader threads for non-blocking stdout/stderr
# ----------------------------------------------------------
def start_reader_threads(uid: int, process: subprocess.Popen):
    stop_event = threading.Event()
    reader_stop_flags[uid] = stop_event
    stdout_buffers[uid] = []
    stderr_buffers[uid] = []

    def read_stdout():
        try:
            while not stop_event.is_set():
                line = process.stdout.readline()
                if line == "" and process.poll() is not None:
                    break
                if line:
                    stdout_buffers[uid].append(line)
        except Exception:
            pass

    def read_stderr():
        try:
            while not stop_event.is_set():
                line = process.stderr.readline()
                if line == "" and process.poll() is not None:
                    break
                if line:
                    stderr_buffers[uid].append(line)
        except Exception:
            pass

    t1 = threading.Thread(target=read_stdout, daemon=True)
    t2 = threading.Thread(target=read_stderr, daemon=True)
    reader_threads[uid] = {"stdout": t1, "stderr": t2}
    t1.start()
    t2.start()


def stop_reader_threads(uid: int):
    ev = reader_stop_flags.get(uid)
    if ev:
        ev.set()
    rt = reader_threads.get(uid) or {}
    # threads are daemon — they will exit, but we join briefly if present
    for k, t in rt.items():
        try:
            t.join(timeout=0.5)
        except:
            pass
    reader_threads.pop(uid, None)
    reader_stop_flags.pop(uid, None)
    stdout_buffers.pop(uid, None)
    stderr_buffers.pop(uid, None)


# ----------------------------------------------------------
# Auto-kill coroutine
# ----------------------------------------------------------
async def auto_kill(uid: int):
    await asyncio.sleep(AUTO_KILL_SECONDS)
    if uid in running_processes:
        try:
            running_processes[uid].kill()
        except:
            pass
        running_processes.pop(uid, None)
        process_inputs.pop(uid, None)
        stop_reader_threads(uid)
        try:
            await bot.send_message(uid, "⏳ 5 मिनट पूरे — आपका Python बंद कर दिया गया ✓")
        except:
            pass


# ----------------------------------------------------------
# /start
# ----------------------------------------------------------
@dp.message(Command("start"))
async def start_cmd(message: Message):
    await message.answer(
        "👋 Welcome! नीचे Menu से कोई भी ऑप्शन चुनें:",
        reply_markup=main_menu()
    )


# ----------------------------------------------------------
# BUTTON HANDLERS (callback queries)
# ----------------------------------------------------------
@dp.callback_query()
async def callback_handler(call):
    uid = call.from_user.id

    if call.data == "run_py":
        await call.message.answer("📁 कोई भी .py फ़ाइल भेजो — मैं चला दूँगा!")

    elif call.data == "send_r":
        await call.message.answer("💻 /r <command>\nजैसे: /r print('hello')")

    elif call.data == "kill_my":
        if uid not in running_processes:
            await call.message.answer("❌ कोई Python process नहीं चल रहा!")
        else:
            try:
                running_processes[uid].kill()
            except:
                pass
            running_processes.pop(uid, None)
            process_inputs.pop(uid, None)
            stop_reader_threads(uid)
            await call.message.answer("🛑 आपका Python process kill कर दिया गया ✓")

    elif call.data == "kill_all":
        if uid != OWNER_ID:
            await call.message.answer("❌ यह सिर्फ OWNER चला सकता है!")
            return

        if not running_processes:
            await call.message.answer("🔹 अभी कोई Python process नहीं चल रहा!")
            return

        killed = 0
        for user in list(running_processes.keys()):
            try:
                running_processes[user].kill()
                killed += 1
            except:
                pass
            running_processes.pop(user, None)
            process_inputs.pop(user, None)
            stop_reader_threads(user)

        await call.message.answer(f"🔥 सभी {killed} Python processes kill कर दिए गए ✓")

    elif call.data == "cmds":
        cmds = load_commands()
        if not cmds:
            await call.message.answer("⚠ commands.txt खाली है!")
        else:
            await call.message.answer("📜 Commands:\n" + "\n".join(cmds))

    elif call.data == "help":
        await help_cmd(call.message)


# ----------------------------------------------------------
# Handle .py file upload
# ----------------------------------------------------------
@dp.message(F.document)
async def handle_py(message: Message):
    if not message.document.file_name.endswith(".py"):
        await message.answer("❗ सिर्फ .py फाइल भेजो!")
        return

    os.makedirs(DOWNLOAD_FOLDER, exist_ok=True)
    path = f"{DOWNLOAD_FOLDER}/{message.document.file_name}"
    await bot.download(message.document, path)

    uid = message.from_user.id

    # If user already has a process, kill old one
    if uid in running_processes:
        try:
            running_processes[uid].kill()
        except:
            pass
        running_processes.pop(uid, None)
        process_inputs.pop(uid, None)
        stop_reader_threads(uid)

    try:
        process = subprocess.Popen(
            ["python3", path],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1  # line-buffered
        )
    except Exception as e:
        # try to detect missing python or similar
        await message.answer(f"❌ Process start error:\n{e}")
        return

    running_processes[uid] = process
    process_inputs[uid] = process.stdin

    # start reader threads
    start_reader_threads(uid, process)

    # schedule auto kill
    asyncio.create_task(auto_kill(uid))

    await message.answer(
        f"🟢 `{message.document.file_name}` चल रहा है!\n"
        "💻 /r <cmd> भेजकर Python में command डालो\n"
        f"⏳ Auto Kill = {AUTO_KILL_SECONDS // 60} मिनट"
    )


# ----------------------------------------------------------
# /r COMMAND: send input to running python (non-blocking)
# ----------------------------------------------------------
@dp.message(F.text.startswith("/r "))
async def run_cmd(message: Message):
    uid = message.from_user.id

    if uid not in running_processes:
        await message.answer("❌ आपका Python process चल नहीं रहा!")
        return

    cmd = message.text.replace("/r ", "")
    process = running_processes[uid]

    try:
        # write to stdin
        process.stdin.write(cmd + "\n")
        process.stdin.flush()

        # give process a small time to respond
        await asyncio.sleep(0.3)

        # gather available buffered output
        out_lines = []
        err_lines = []

        out_buf = stdout_buffers.get(uid, [])
        err_buf = stderr_buffers.get(uid, [])

        # pop all current lines
        if out_buf:
            out_lines = out_buf.copy()
            stdout_buffers[uid] = []
        if err_buf:
            err_lines = err_buf.copy()
            stderr_buffers[uid] = []

        reply = "".join(out_lines) + "".join(err_lines)
        if not reply.strip():
            reply = "✔ Command भेज दिया गया."
        # trim very long outputs
        if len(reply) > 4000:
            reply = reply[:3900] + "\n\n...output truncated..."

        await message.answer(f"🖥 Output:\n```\n{reply}\n```", parse_mode="Markdown")
    except Exception as e:
        # try auto-install missing libs if possible
        text = str(e)
        try:
            extra = await auto_install_missing_lib(text)
            await message.answer(f"❌ Error:\n{e}\n\n{extra}")
        except:
            await message.answer(f"❌ Error:\n{e}")


# ----------------------------------------------------------
# /runfile - run commands from commands.txt into user's python
# ----------------------------------------------------------
@dp.message(Command("runfile"))
async def runfile_cmd(message: Message):
    uid = message.from_user.id

    if uid not in running_processes:
        await message.answer("❌ आपका Python process चल नहीं रहा! पहले .py file भेजो या नया process शुरू करो.")
        return

    cmds = load_commands()
    if not cmds:
        await message.answer("⚠ commands.txt खाली है!")
        return

    process = running_processes[uid]

    sent = 0
    for c in cmds:
        try:
            process.stdin.write(c + "\n")
            process.stdin.flush()
            sent += 1
            # small delay between commands
            await asyncio.sleep(0.15)
        except Exception as e:
            await message.answer(f"❌ Error while sending command: {e}")
            return

    await asyncio.sleep(0.4)
    # collect output
    out = "".join(stdout_buffers.get(uid, []))
    err = "".join(stderr_buffers.get(uid, []))
    stdout_buffers[uid] = []
    stderr_buffers[uid] = []

    reply = (out or "") + (err or "")
    if not reply.strip():
        reply = f"✔ {sent} commands भेज दिए गए."
    if len(reply) > 4000:
        reply = reply[:3900] + "\n\n...output truncated..."

    await message.answer(f"🖥 Result:\n```\n{reply}\n```", parse_mode="Markdown")


# ----------------------------------------------------------
# /kill - kill own process
# ----------------------------------------------------------
@dp.message(Command("kill"))
async def kill_me(message: Message):
    uid = message.from_user.id
    if uid not in running_processes:
        await message.answer("❌ कोई Python नहीं चल रहा!")
        return

    try:
        running_processes[uid].kill()
    except:
        pass

    running_processes.pop(uid, None)
    process_inputs.pop(uid, None)
    stop_reader_threads(uid)

    await message.answer("🛑 आपका Python kill कर दिया गया ✓")


# ----------------------------------------------------------
# /help
# ----------------------------------------------------------
@dp.message(Command("help"))
async def help_cmd(message: Message):
    await message.answer("""
📌 *Bot Help*

▶️ Send a .py file → Auto Run  
💻 /r <cmd> → Send input to running Python  
🛑 /kill → Kill your Python process  
🔥 /killall → Kill all (Owner only)
📜 /cmds → Show commands.txt 
🔁 /runfile → Execute commands from commands.txt
""", parse_mode="Markdown")


# ----------------------------------------------------------
# /cmds - show commands.txt quick
# ----------------------------------------------------------
@dp.message(Command("cmds"))
async def cmds_cmd(message: Message):
    cmds = load_commands()
    if not cmds:
        await message.answer("⚠ commands.txt खाली है!")
    else:
        await message.answer("📜 Commands:\n" + "\n".join(cmds))


# ----------------------------------------------------------
# Graceful shutdown cleanup on bot stop
# ----------------------------------------------------------
async def shutdown_cleanup():
    for uid, proc in list(running_processes.items()):
        try:
            proc.kill()
        except:
            pass
        stop_reader_threads(uid)
    running_processes.clear()
    process_inputs.clear()


# ----------------------------------------------------------
# START BOT
# ----------------------------------------------------------
async def main():
    try:
        await dp.start_polling(bot)
    finally:
        await shutdown_cleanup()


if __name__ == "__main__":
    asyncio.run(main())
