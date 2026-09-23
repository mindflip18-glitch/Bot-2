import os
import time
import math
import json
import asyncio
import re
import threading
import gc
import shutil
from PIL import Image
from http.server import BaseHTTPRequestHandler, HTTPServer
from pyrogram import Client, filters, types
from pyrogram.errors import MessageNotModified, FloodWait

# ==========================================
# 🌐 HUGGING FACE DUMMY SERVER
# ==========================================
class DummyHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-type', 'text/plain')
        self.end_headers()
        self.wfile.write(b"Bot is Running on Hugging Face 16GB RAM Server!")
    def log_message(self, format, *args):
        pass 

def keep_alive():
    server = HTTPServer(('0.0.0.0', 7860), DummyHandler)
    server.serve_forever()

threading.Thread(target=keep_alive, daemon=True).start()

# ==========================================
# 🔐 SECRETS SETUP
# ==========================================
API_ID = int(os.environ.get("API_ID", 0))
API_HASH = os.environ.get("API_HASH", "")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "")

print("🔍 Checking Secrets...", flush=True)
bot = Client("ultimate_vip_hf", api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN, workers=10, in_memory=True, sleep_threshold=120)

# ==========================================
# 🧠 MASTER LOCKS (Concurrency + 🛡️ ANTI-SPAM)
# ==========================================
pipeline_lock = None
dl_lock = None
edit_lock = None
ul_lock = None
msg_lock = None 

def get_locks():
    global pipeline_lock, dl_lock, edit_lock, ul_lock, msg_lock
    if pipeline_lock is None:
        pipeline_lock = asyncio.Semaphore(3) 
        dl_lock = asyncio.Semaphore(3)       
        edit_lock = asyncio.Semaphore(3)     
        ul_lock = asyncio.Semaphore(3)       
        msg_lock = asyncio.Lock() 
    return pipeline_lock, dl_lock, edit_lock, ul_lock, msg_lock

# ==========================================
# 🧠 GLOBAL VARIABLES
# ==========================================
user_thumbs = {}
user_captions = {}       
user_compress = {}  
user_audio_pref = {}  

cancel_tasks = {}
progress_times = {} 
thumb_download_tasks = {} 

user_internal_counter = {}
user_ul_ticket = {}
user_display_counter = {}

user_video_queue = {}
user_processing_queues = {}
active_workers = {}
user_batch_timer = {}

if not os.path.exists("downloads"):
    os.makedirs("downloads")

def humanbytes(size):
    if not size: return "0 B"
    power = 2**10
    Dic_powerN = {0: ' ', 1: 'K', 2: 'M', 3: 'G', 4: 'T'}
    n = 0
    while size > power:
        size /= power
        n += 1
    return str(round(size, 2)) + " " + Dic_powerN[n] + 'B'

async def safe_edit(message, text, reply_markup=None):
    if not message: return
    for _ in range(3): 
        try:
            await message.edit(text, reply_markup=reply_markup)
            break
        except FloodWait as e:
            await asyncio.sleep(e.value + 2) 
        except MessageNotModified:
            break
        except Exception:
            pass

async def progress_bar(current, total, ud_type, message, start, task_id):
    if cancel_tasks.get(task_id): raise Exception("CANCELLED_BY_USER")
    now = time.time()
    
    progress_times[task_id] = now
    last_edit = progress_times.get(f"{task_id}_edit", 0)
    
    if now - last_edit >= 30.0 or current == total:
        progress_times[f"{task_id}_edit"] = now
        percentage = current * 100 / total if total else 0
        diff = now - start
        speed = current / diff if diff > 0 else 0
        time_to_completion = round((total - current) / speed) * 1000 if speed > 0 else 0
        progress = "[{0}{1}] \n".format(''.join(["█" for i in range(math.floor(percentage / 5))]), ''.join(["░" for i in range(20 - math.floor(percentage / 5))]))
        tmp = progress + "{0} of {1}\n⚡ Speed: {2}/s\n⏳ ETA: {3} sec".format(humanbytes(current), humanbytes(total), humanbytes(speed), round(time_to_completion / 1000))
        keyboard = types.InlineKeyboardMarkup([[types.InlineKeyboardButton("🚫 Cancel", callback_data=f"cancel_{task_id}")]])
        
        try:
            if message: await message.edit(text=f"⏳ **{ud_type}**\n\n{tmp}", reply_markup=keyboard)
        except MessageNotModified:
            pass
        except FloodWait as e:
            await asyncio.sleep(e.value + 2)

@bot.on_callback_query(filters.regex(r"^cancel_"))
async def cancel_cb(client, query):
    task_id = query.data.split("_")[1]
    cancel_tasks[task_id] = True
    await query.message.edit("🚫 **Process Cancelled by User!**")

# ==========================================
# 🆕 ADVANCED RESTART (History Clear)
# ==========================================
@bot.on_message(filters.command("restart") & filters.private)
async def restart_bot(client, message):
    user_id = message.from_user.id
    
    msg = await message.reply("🔄 **Bot ko reset kiya jaa raha hai...**")
    
    if user_id in user_batch_timer:
        user_batch_timer[user_id].cancel()
        user_batch_timer.pop(user_id, None)
        
    if user_id in active_workers:
        if not active_workers[user_id].done():
            active_workers[user_id].cancel()
        active_workers.pop(user_id, None)
        
    user_video_queue.pop(user_id, None)
    user_processing_queues.pop(user_id, None)
    
    user_thumbs.pop(user_id, None)
    user_captions.pop(user_id, None)
    user_audio_pref.pop(user_id, None)
    
    user_display_counter.pop(user_id, None)
    user_ul_ticket.pop(user_id, None)
    user_internal_counter.pop(user_id, None)
    
    if os.path.exists("downloads"):
        shutil.rmtree("downloads", ignore_errors=True)
        os.makedirs("downloads", exist_ok=True)
        
    await msg.edit("✅ **Bot bilkul naya ho gaya hai!**\nSaari purani history, ruki hui videos, aur queues force-clear kar di gayi hain.\n\n👇 **Ab aap fresh Thumbnail bhej kar naya drama shuru kar sakte hain.**")

# ==========================================
# 🆕 SMART RENAME ENGINE
# ==========================================
def smart_rename(original_name, custom_caption):
    ep_num, se_num, quality, year = "", "", "", ""
    
    se_match = re.search(r'(?i)s(\d{1,2})[ex](\d{1,4})', original_name)
    if se_match:
        se_num = se_match.group(1)
        ep_num = se_match.group(2)
    else:
        ep_match = re.search(r'(?i)(?:ep|episode)[\s\-\._]*(\d{1,4})', original_name)
        if ep_match: ep_num = ep_match.group(1)
        s_match = re.search(r'(?i)\b(?:s|season)[\s\-\._]*(\d{1,2})\b', original_name)
        if s_match: se_num = s_match.group(1)
        
    q_match = re.search(r'(?i)(480p|720p|1080p|2160p|4k)', original_name)
    if q_match: quality = q_match.group(1)
        
    y_match = re.search(r'\b(19\d{2}|20\d{2})\b', original_name)
    if y_match: year = y_match.group(1)

    final_name = custom_caption.strip()
    if final_name.lower().endswith('.mkv'): final_name = final_name[:-4].strip()
    elif final_name.lower().endswith('.mp4'): final_name = final_name[:-4].strip()
    
    lines = final_name.split('\n')
    title_line = lines[0].strip()
    
    se_ep_str = ""
    if se_num: se_ep_str += f"S{int(se_num):02d}"
    if ep_num: se_ep_str += f"EP{int(ep_num):02d}"
    
    tags_list = []
    if se_ep_str: tags_list.append(se_ep_str)
    if year: tags_list.append(f"({year})")
    if quality: tags_list.append(quality)
    perfect_tags = " ".join(tags_list)
    
    match = re.search(r'(?i)(\(\s*19\d{2}\s*\)|\(\s*20\d{2}\s*\)|\b19\d{2}\b|\b20\d{2}\b|\bS\d{1,2}\b|\bEP\d{1,4}\b|480p|720p|1080p|2160p|4k)', title_line)
    
    if match and perfect_tags:
        name_part = title_line[:match.start()].strip()
        extra_part = title_line[match.start():]
        
        extra_part = re.sub(r'(?i)\(\s*19\d{2}\s*\)|\(\s*20\d{2}\s*\)|\b19\d{2}\b|\b20\d{2}\b', '', extra_part)
        extra_part = re.sub(r'(?i)\bS\d{1,2}EP\d{1,4}\b', '', extra_part)
        extra_part = re.sub(r'(?i)\bS\d{1,2}\b', '', extra_part)
        extra_part = re.sub(r'(?i)\bEP\d{1,4}\b', '', extra_part)
        extra_part = re.sub(r'(?i)\{EP\}|\[EP\]|EPXX', '', extra_part)
        extra_part = re.sub(r'(?i)(480p|720p|1080p|2160p|4k)', '', extra_part)
        
        extra_part = re.sub(r'[\-\_]+', ' ', extra_part)
        extra_part = re.sub(r'\s+', ' ', extra_part).strip()
        
        new_title = f"{name_part} {perfect_tags} {extra_part}".strip()
    else:
        if perfect_tags:
            new_title = f"{title_line} {perfect_tags}".strip()
        else:
            new_title = title_line
            
    lines[0] = new_title
    return '\n'.join(lines)

@bot.on_message(filters.command("compress") & filters.private)
async def toggle_compress_mode(client, message):
    await message.reply("🗜 **Compression Mode is Disabled!**\n*(Aapne strictly Original Quality mangi hai, isliye ab video quality kabhi kam nahi hogi.)*")

# ==========================================
# 🆕 THUMBNAIL PNG/JPG FIX (With FloodWait Protection)
# ==========================================
@bot.on_message(filters.photo & filters.private)
async def save_thumb(client, message):
    user_id = message.from_user.id
    photo_id = message.id 
    temp_path = f"downloads/temp_thumb_{user_id}_{photo_id}.jpg" 
    processed_path = f"downloads/thumb_{user_id}.jpg"
    
    user_display_counter[user_id] = 0
    user_ul_ticket[user_id] = 1
    
    msg = await message.reply("📥 **Thumbnail save kiya jaa raha hai...**", quote=True)
    
    await message.download(file_name=temp_path)
    
    try:
        img = Image.open(temp_path)
        img = img.convert("RGB")
        img.save(processed_path, "JPEG")
        
        user_thumbs[user_id] = processed_path
        if os.path.exists(temp_path):
            os.remove(temp_path)
            
        # 🆕 FloodWait bypass ke liye safe_edit add kiya gaya
        await safe_edit(msg, "✅ **Thumbnail Saved Perfectly! (Tickets Reset to 1)**\n👇 **अब इस शो के लिए MAIN CAPTION लिखकर भेजो।**")
    except Exception as e:
        await safe_edit(msg, f"❌ **Thumbnail me problem aayi! Dusra screenshot lekar bhejein.**\nError: `{e}`")

# ==========================================
# 🆕 CAPTION & AUDIO OPTION SELECTION
# ==========================================
@bot.on_message(filters.text & filters.private)
async def save_caption(client, message):
    user_id = message.from_user.id
    if message.text.startswith('/'): return 
    
    user_captions[user_id] = message.text
    
    user_display_counter[user_id] = 0
    user_ul_ticket[user_id] = 1
    
    keyboard = types.InlineKeyboardMarkup([
        [types.InlineKeyboardButton("🎧 Option 1: Default Audio (Code वाला)", callback_data="audio_default")],
        [types.InlineKeyboardButton("🔊 Option 2: Keep Original Audio (100% Same)", callback_data="audio_original")]
    ])
    
    await message.reply("✅ **Main Caption Set! (Tickets Reset to 1)**\n\n👇 **अब Audio का Option सेलेक्ट करो:**", reply_markup=keyboard, quote=True)

@bot.on_callback_query(filters.regex(r"^audio_"))
async def audio_selection_cb(client, query):
    user_id = query.from_user.id
    choice = query.data.split("_")[1]
    
    if choice == "default":
        user_audio_pref[user_id] = "default"
        await safe_edit(query.message, "✅ **Option 1 Selected:** Default Audio (Hindi Code Logic) Applied!\n\n🚀 **अब धड़ाधड़ वीडियोज़ भेजना शुरू करो! (No limit)**")
    elif choice == "original":
        user_audio_pref[user_id] = "original"
        await safe_edit(query.message, "✅ **Option 2 Selected:** Original Audio (100% Same) Applied!\n\n🚀 **अब धड़ाधड़ वीडियोज़ भेजना शुरू करो! (No limit)**")

@bot.on_message((filters.video | filters.document) & filters.private)
async def video_collector(client, message):
    user_id = message.from_user.id
    
    current_caption = user_captions.get(user_id)
    if not current_caption:
        await message.reply("⚠️ **पहले Thumbnail और Caption भेजो!**", quote=True)
        return

    if user_id not in user_audio_pref:
        await message.reply("⚠️ **कृपया पहले Audio Option सेलेक्ट करें (Caption वाले मेसेज में)!**", quote=True)
        return

    if user_id not in user_video_queue:
        user_video_queue[user_id] = []
    
    user_video_queue[user_id].append(message)
    
    if user_id in user_batch_timer:
        user_batch_timer[user_id].cancel()
        
    user_batch_timer[user_id] = asyncio.create_task(process_batch(client, user_id))

async def process_batch(client, user_id):
    try:
        await asyncio.sleep(15) 
    except asyncio.CancelledError:
        return
        
    messages = user_video_queue.pop(user_id, [])
    if not messages: return
    
    messages.sort(key=lambda m: m.id)
    
    current_thumb = user_thumbs.get(user_id)
    current_caption = user_captions.get(user_id)
    
    if user_id not in user_processing_queues:
        user_processing_queues[user_id] = asyncio.Queue()
    
    for msg in messages:
        user_display_counter[user_id] = user_display_counter.get(user_id, 0) + 1
        ticket = user_display_counter[user_id]
        
        await user_processing_queues[user_id].put({
            'vid_message': msg,
            'status_msg': None,
            'thumb_path': current_thumb,
            'custom_cap': current_caption,
            'ticket': ticket,
            'internal_id': ticket
        })

    if user_id not in active_workers or active_workers[user_id].done():
        active_workers[user_id] = asyncio.create_task(factory_worker_loop(client, user_id))

async def factory_worker_loop(client, user_id):
    async def worker():
        while True:
            try:
                item = user_processing_queues[user_id].get_nowait()
            except asyncio.QueueEmpty:
                break 
                
            try:
                await process_single_video(client, user_id, item)
            except Exception as e:
                print(f"Worker Error: {e}")

    workers = [asyncio.create_task(worker()) for _ in range(3)]
    await asyncio.gather(*workers)

async def process_single_video(client, user_id, item):
    pipe_lock, dl_lock, edit_lock, ul_lock, msg_lock = get_locks()
    
    vid_message = item['vid_message']
    thumb_path = item['thumb_path']
    custom_cap = item['custom_cap']
    ticket = item['ticket']
    my_internal = item['internal_id']
    
    status_msg = item.get('status_msg')
    if not status_msg:
        try:
            status_msg = await vid_message.reply(f"⏳ **Processing Started! (Ticket: #{ticket})**", quote=True)
        except FloodWait as e:
            await asyncio.sleep(e.value + 1)
            try: status_msg = await vid_message.reply(f"⏳ **Processing Started! (Ticket: #{ticket})**", quote=True)
            except: pass
        except: pass

    task_id = str(status_msg.id) if status_msg else str(vid_message.id)
    cancel_tasks[task_id] = False
    
    file_path = ""
    out_path = ""
    upload_path = ""
    task_dir = ""
    
    process_success = False
    last_error_caught = "Unknown Issue"
    
    try:
        for attempt in range(1, 4): 
            try:
                if cancel_tasks.get(task_id): raise Exception("CANCELLED_BY_USER")
                
                raw_text = "Video.mkv"
                if vid_message.caption:
                    raw_text = vid_message.caption.split('\n')[0][:200].strip() 
                elif vid_message.video and vid_message.video.file_name:
                    raw_text = vid_message.video.file_name
                elif vid_message.document and vid_message.document.file_name:
                    raw_text = vid_message.document.file_name
                    
                if custom_cap:
                    final_vip_name = smart_rename(raw_text, custom_cap)
                else:
                    final_vip_name = raw_text

                if not final_vip_name.lower().endswith(('.mkv', '.mp4')): 
                    final_vip_name += ".mkv"
                    
                ext = ".mp4" if final_vip_name.lower().endswith(".mp4") else ".mkv"

                file_path = f"downloads/raw_unq_{task_id}{ext}"
                out_path = f"downloads/proc_unq_{task_id}{ext}"

                async with pipe_lock: 
                    # GATE 1: DOWNLOAD
                    async with dl_lock:
                        if os.path.exists(file_path): os.remove(file_path)
                        start_time = time.time()
                        progress_times[task_id] = time.time()
                        
                        await safe_edit(status_msg, f"📥 **Downloading File... (Ticket: #{ticket})**")
                        
                        dl_task = asyncio.create_task(
                            client.download_media(
                                message=vid_message, file_name=file_path,
                                progress=progress_bar, progress_args=(f"📥 Downloading File... (Ticket #{ticket})", status_msg, start_time, task_id)
                            )
                        )
                        
                        while not dl_task.done():
                            await asyncio.sleep(5)
                            if cancel_tasks.get(task_id):
                                dl_task.cancel()
                                raise Exception("CANCELLED_BY_USER")
                            last_update = progress_times.get(task_id, time.time())
                            if time.time() - last_update > 900:
                                dl_task.cancel()
                                raise asyncio.TimeoutError("Download Atak Gaya (Timeout 15 Min)")
                                
                        if dl_task.exception():
                            raise dl_task.exception()
                    
                    # GATE 2: ORIGINAL FAST EDITING 
                    async with edit_lock:
                        await safe_edit(status_msg, f"🔍 **Scanning Tracks & Audio... (Ticket #{ticket})**")
                        
                        cmd_probe = f'ffprobe -v quiet -print_format json -show_streams "{file_path}"'
                        proc = await asyncio.create_subprocess_shell(cmd_probe, stdout=asyncio.subprocess.PIPE)
                        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=60)
                        
                        streams = json.loads(stdout).get('streams', [])
                        
                        audio_streams = []
                        has_sub = False
                        for stream in streams:
                            if stream.get('codec_type') == 'audio':
                                audio_streams.append(stream)
                            elif stream.get('codec_type') == 'subtitle':
                                has_sub = True

                        if has_sub and ext == ".mp4":
                            ext = ".mkv"
                            out_path = f"downloads/proc_unq_{task_id}{ext}"
                            final_vip_name = final_vip_name[:-4] + ".mkv"
                        else:
                            out_path = f"downloads/proc_unq_{task_id}{ext}"

                        audio_pref = user_audio_pref.get(user_id, "default")
                        
                        if audio_pref == "original":
                            aud_cmd = "-map 0:a? " 
                            aud_meta = "-c:a copy "
                        else:
                            hindi_idx = None
                            for idx, stream in enumerate(audio_streams):
                                tags = stream.get('tags', {})
                                lang = str(tags.get('language', '')).upper()
                                
                                if lang in ['HI', 'HIN', 'HINDI']:
                                    hindi_idx = idx
                                    break
                                    
                            if hindi_idx is None:
                                for idx, stream in enumerate(audio_streams):
                                    tags = stream.get('tags', {})
                                    tag_values = " ".join([str(v) for v in tags.values()]).upper()
                                    
                                    if re.search(r'(CHINESE|KOREAN|KOR|ENG|ENGLISH|TAMIL|TELUGU)', tag_values):
                                        continue
                                        
                                    if re.search(r'(HINDI|\bHIN\b|\[HIN\]|\(HIN\)|_HIN_|-HIN-|\.HIN\.)', tag_values):
                                        hindi_idx = idx
                                        break

                            if hindi_idx is not None:
                                aud_cmd = f"-map 0:a:{hindi_idx} "
                                aud_meta = '-c:a aac -ac 2 -b:a 128k -disposition:a:0 default -metadata:s:a:0 language="hin" -metadata:s:a:0 title="Hindi Audio" '
                            else:
                                aud_cmd = "-map 0:a? " 
                                aud_meta = "-c:a copy "
                        
                        sub_cmd = "-map 0:s? " if has_sub else ""
                        sub_meta = '-metadata:s:s title="@GTKOREANDRAMA" ' if has_sub else ''
                        
                        clean_title = final_vip_name.rsplit('.', 1)[0].replace('"', '')
                        global_meta = f'-metadata title="{clean_title}" '
                        
                        v_codec = "-c:v copy"
                        process_text = "🛠 Processing HD Video Tracks"

                        await safe_edit(status_msg, f"{process_text}... (Ticket #{ticket})")

                        cmd = f'ffmpeg -nostdin -hide_banner -loglevel error -y -ignore_unknown -threads 1 -i "{file_path}" -map 0:V:0 {aud_cmd} {sub_cmd} {v_codec} {aud_meta} -c:s copy {sub_meta} {global_meta} "{out_path}"'
                            
                        process = await asyncio.create_subprocess_shell(cmd)
                        
                        start_edit_time = time.time()
                        last_edit_update = time.time()
                        
                        while True:
                            if cancel_tasks.get(task_id):
                                try: process.kill()
                                except: pass
                                raise Exception("CANCELLED_BY_USER")
                            if process.returncode is not None:
                                break
                            try:
                                await asyncio.wait_for(process.wait(), timeout=5.0)
                                break 
                            except asyncio.TimeoutError:
                                now = time.time()
                                if now - start_edit_time > 1800:
                                    try: process.kill()
                                    except: pass
                                    raise Exception("FFmpeg Time Out (30 mins limit)")
                                    
                                if now - last_edit_update >= 30:
                                    last_edit_update = now
                                    elapsed = int(now - start_edit_time)
                                    await safe_edit(status_msg, f"🛠 **{process_text} (Ticket #{ticket})**\n*(⏱ Active for {elapsed} Sec.)*")
                                continue 

                        out_w, out_h, vid_duration = 1280, 720, 0
                        if os.path.exists(out_path) and os.path.getsize(out_path) > 1024:
                            p_cmd = f'ffprobe -v quiet -print_format json -show_format -show_streams "{out_path}"'
                            p_proc = await asyncio.create_subprocess_shell(p_cmd, stdout=asyncio.subprocess.PIPE)
                            p_out, _ = await asyncio.wait_for(p_proc.communicate(), timeout=30)
                            probe_data = json.loads(p_out)
                            if 'format' in probe_data and 'duration' in probe_data['format']:
                                vid_duration = int(float(probe_data['format']['duration']))
                            for st in probe_data.get('streams', []):
                                if st.get('codec_type') == 'video':
                                    out_w = st.get('width', 1280)
                                    out_h = st.get('height', 720)
                                    break
                        else:
                            raise Exception("Output file corrupted. Please Check FFmpeg on Server.")

                        task_dir = f"downloads/{task_id}"
                        os.makedirs(task_dir, exist_ok=True)
                        upload_path = os.path.join(task_dir, final_vip_name)
                        if os.path.exists(upload_path): os.remove(upload_path)
                        os.rename(out_path, upload_path)
                        
                # GATE 3: UPLOAD 
                while user_ul_ticket.get(user_id, 1) < my_internal:
                    await safe_edit(status_msg, f"⏳ **Edit done! Waiting for previous episodes to upload... (Ticket: #{ticket})**")
                    await asyncio.sleep(4)
                    
                async with ul_lock:
                    async with msg_lock:
                        await asyncio.sleep(3) 
                        progress_times[task_id] = time.time()
                        
                        upload_thumb = thumb_path if (thumb_path and os.path.exists(thumb_path)) else None
                        
                        if getattr(vid_message, "video", None):
                            ul_task = asyncio.create_task(
                                vid_message.reply_video(
                                    video=upload_path, thumb=upload_thumb, caption=final_vip_name, 
                                    supports_streaming=True, width=out_w, height=out_h, duration=vid_duration, 
                                    progress=progress_bar, progress_args=(f"📤 Uploading in Sequence... (Ticket #{ticket})", status_msg, time.time(), task_id),
                                    quote=True 
                                )
                            )
                        else:
                            ul_task = asyncio.create_task(
                                vid_message.reply_document(
                                    document=upload_path, file_name=final_vip_name, thumb=upload_thumb, caption=final_vip_name, 
                                    progress=progress_bar, progress_args=(f"📤 Uploading Document... (Ticket #{ticket})", status_msg, time.time(), task_id),
                                    quote=True 
                                )
                            )
                        
                    while not ul_task.done():
                        await asyncio.sleep(5)
                        if cancel_tasks.get(task_id):
                            ul_task.cancel()
                            raise Exception("CANCELLED_BY_USER")
                        last_update = progress_times.get(task_id, time.time())
                        if time.time() - last_update > 900:
                            ul_task.cancel()
                            raise asyncio.TimeoutError("Upload Atak Gaya (Timeout 15 Min)")
                            
                    if ul_task.exception():
                        raise ul_task.exception()
                        
                process_success = True
                try: 
                    if status_msg: await status_msg.delete()
                except: pass
                break 
                
            except Exception as e:
                last_error_caught = str(e) 
                
                if "CANCELLED_BY_USER" in str(e):
                    await safe_edit(status_msg, "🚫 **Process Cancelled by User!**")
                    break
                    
                await safe_edit(status_msg, f"⚠️ **Failed (Attempt {attempt}/3)!**\n`{str(e)[:50]}`\n*(Restarting in 5s...)*")
                
                if os.path.exists(file_path): os.remove(file_path)
                if os.path.exists(out_path): os.remove(out_path)
                try:
                    if 'upload_path' in locals() and os.path.exists(upload_path): os.remove(upload_path)
                    if 'task_dir' in locals() and os.path.exists(task_dir): os.rmdir(task_dir)
                except: pass
                
                await asyncio.sleep(5)
                
        if not process_success and not cancel_tasks.get(task_id):
            await safe_edit(status_msg, f"❌ **Permanently Failed (Ticket #{ticket}).**\n**Reason:** `{last_error_caught[:150]}`\n*(Moving to next episode...)*")
            
        if user_ul_ticket.get(user_id, 1) == my_internal: 
            user_ul_ticket[user_id] = user_ul_ticket.get(user_id, 1) + 1
    
    finally:
        for path in [file_path, out_path]:
            if os.path.exists(path):
                try: os.remove(path)
                except: pass
                
        try:
            if 'upload_path' in locals() and os.path.exists(upload_path): 
                os.remove(upload_path)
            if 'task_dir' in locals() and os.path.exists(task_dir): 
                os.rmdir(task_dir)
        except: pass

        gc.collect()

if __name__ == "__main__":
    print("🚀 THE SUPERFAST ANTI-SPAM 3-X ENGINE IS STARTING...", flush=True)
    bot.run()
