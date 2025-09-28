import discord
import re
import aiohttp
import pytesseract
from PIL import Image, ImageOps
import io
import hashlib
from collections import defaultdict

# ===== CONFIG =====
TOKEN = ""
GUILD_ID = 1420368738686861337
PROOF_CHANNEL_ID = 1421584159285186651 #ห่องที่จะให้บอทตรวจรูป
ROLE_ID = 1421583568265543791 # ยศที่จะให้
REQUIRED_PROOF = 3 #3 ดิส
MAX_INVALID_ATTEMPTS = 3 #เตือน

ADMIN_IDS = {}  # แอดมินไม่โดนลบ/เตะ

intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True
intents.members = True
client = discord.Client(intents=intents)

user_proofs = defaultdict(int)
user_invalid_attempts = defaultdict(int)
user_image_hashes = defaultdict(set)

INVITE_REGEX = re.compile(
    r"(?:https?:\/\/)?(?:www\.)?(?:discord\.gg|discord(?:app)?\.com\/invite)\/([a-zA-Z0-9-]+)",
    re.IGNORECASE
)

# ===== ตรวจรูปซ้ำ =====
def image_hash_from_bytes(img_bytes: bytes) -> str:
    with Image.open(io.BytesIO(img_bytes)) as im:
        im = im.convert("L")  # ขาวดำ
        im = ImageOps.autocontrast(im)
        im.thumbnail((800, 800))
        bio = io.BytesIO()
        im.save(bio, format="PNG")
        return hashlib.sha256(bio.getvalue()).hexdigest()

# ===== OCR =====
def ocr_from_bytes(img_bytes: bytes) -> str:
    with Image.open(io.BytesIO(img_bytes)) as im:
        im = im.convert("L")  # ขาวดำ
        im = ImageOps.autocontrast(im)
        return pytesseract.image_to_string(im)

@client.event
async def on_message(message: discord.Message):
    if message.author.bot or message.channel.id != PROOF_CHANNEL_ID:
        return

    is_admin = message.author.id in ADMIN_IDS

    for attachment in message.attachments:
        if attachment.content_type and "image" in attachment.content_type:
            async with aiohttp.ClientSession() as session:
                async with session.get(attachment.url) as resp:
                    if resp.status != 200:
                        continue
                    img_bytes = await resp.read()

                    try:
                        h = image_hash_from_bytes(img_bytes)
                    except Exception:
                        if not is_admin:
                            await message.delete()
                        await message.channel.send(embed=discord.Embed(
                            title="❌ ไม่สามารถประมวลผลรูป",
                            description=f"{message.author.mention} ระบบไม่สามารถอ่านไฟล์ภาพได้",
                            color=discord.Color.red()
                        ))
                        print(f"[ERROR] OCR read fail for {message.author}")
                        return

                    # ตรวจซ้ำ
                    if h in user_image_hashes[message.author.id]:
                        if not is_admin:
                            await message.delete()
                        await message.channel.send(embed=discord.Embed(
                            title="⚠️ รูปซ้ำ",
                            description=f"{message.author.mention} ส่งรูปซ้ำ ไม่ถูกนับเป็นหลักฐาน",
                            color=discord.Color.orange()
                        ))
                        print(f"[DUPLICATE] {message.author} ส่งรูปซ้ำ")
                        return
                    user_image_hashes[message.author.id].add(h)

                    # OCR
                    try:
                        text = ocr_from_bytes(img_bytes)
                    except Exception:
                        if not is_admin:
                            await message.delete()
                            user_invalid_attempts[message.author.id] += 1
                        attempts = user_invalid_attempts[message.author.id]
                        await message.channel.send(embed=discord.Embed(
                            title="❌ OCR ผิดพลาด",
                            description=f"{message.author.mention} OCR อ่านรูปไม่สำเร็จ\nครั้งที่ผิด: {attempts}/{MAX_INVALID_ATTEMPTS}",
                            color=discord.Color.red()
                        ))
                        print(f"[OCR FAIL] {message.author} ครั้งที่ {attempts}")
                        if not is_admin and attempts >= MAX_INVALID_ATTEMPTS:
                            member = message.guild.get_member(message.author.id)
                            if member:
                                await member.kick(reason="ส่งหลักฐานผิดเกินกำหนด")
                                print(f"[KICK] {message.author} ถูกเตะออก")
                        return

                    # ตรวจ invite
                    matches = INVITE_REGEX.findall(text)
                    if not matches:
                        if not is_admin:
                            await message.delete()
                            user_invalid_attempts[message.author.id] += 1
                        attempts = user_invalid_attempts[message.author.id]
                        await message.channel.send(embed=discord.Embed(
                            title="❌ ไม่พบลิงก์ Invite",
                            description=f"{message.author.mention} ส่งลิงก์ไม่ถูกต้อง\nครั้งที่ผิด: {attempts}/{MAX_INVALID_ATTEMPTS}",
                            color=discord.Color.red()
                        ))
                        print(f"[INVITE FAIL] {message.author} ครั้งที่ {attempts}")
                        if not is_admin and attempts >= MAX_INVALID_ATTEMPTS:
                            member = message.guild.get_member(message.author.id)
                            if member:
                                await member.kick(reason="ส่งหลักฐานผิดเกินกำหนด")
                                print(f"[KICK] {message.author} ถูกเตะออก")
                        return

                    # ตรวจ invite ของเซิร์ฟเวอร์
                    valid_proof = False
                    for code in matches:
                        try:
                            invite = await client.fetch_invite(code, with_counts=False)
                        except Exception:
                            continue
                        if invite.guild and invite.guild.id == GUILD_ID:
                            valid_proof = True
                            user_proofs[message.author.id] += 1
                            proof_count = user_proofs[message.author.id]

                            embed = discord.Embed(
                                title="📌 ตรวจสอบหลักฐานเรียบร้อย",
                                description=f"{message.author.mention} ส่งหลักฐานแล้ว",
                                color=discord.Color.green()
                            )
                            embed.add_field(name="จำนวนหลักฐาน", value=f"{proof_count}/{REQUIRED_PROOF}", inline=False)
                            embed.set_thumbnail(url=message.author.display_avatar.url)
                            await message.channel.send(embed=embed)
                            print(f"[VALID] {message.author} หลักฐาน {proof_count}/{REQUIRED_PROOF}")

                            if proof_count >= REQUIRED_PROOF:
                                member = message.guild.get_member(message.author.id)
                                role = message.guild.get_role(ROLE_ID)
                                if role and member:
                                    await member.add_roles(role)
                                    await message.channel.send(embed=discord.Embed(
                                        title="🎉 ยศสำเร็จ",
                                        description=f"{message.author.mention} ได้รับยศ {role.name}",
                                        color=discord.Color.gold()
                                    ))
                                    print(f"[ROLE] {message.author} ได้รับยศ {role.name}")
                            return

                    if not valid_proof:
                        if not is_admin:
                            await message.delete()
                            user_invalid_attempts[message.author.id] += 1
                        attempts = user_invalid_attempts[message.author.id]
                        await message.channel.send(embed=discord.Embed(
                            title="⚠️ ลิงก์ไม่ใช่ของดิสหลัก",
                            description=f"{message.author.mention} ลิงก์ไม่ถูกต้อง\nครั้งที่ผิด: {attempts}/{MAX_INVALID_ATTEMPTS}",
                            color=discord.Color.red()
                        ))
                        print(f"[INVITE INVALID] {message.author} ครั้งที่ {attempts}")
                        if not is_admin and attempts >= MAX_INVALID_ATTEMPTS:
                            member = message.guild.get_member(message.author.id)
                            if member:
                                await member.kick(reason="ส่งลิงก์ผิดเกินกำหนด")
                                print(f"[KICK] {message.author} ถูกเตะออก")

client.run(TOKEN)
