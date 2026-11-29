"""Welcome card V10 layout extracted from the verified rendering-only implementation."""

import os
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

CARD_W, CARD_H = (1748, 1240)
PHOTO_MIN_W = int(CARD_W * 0.45)
PHOTO_MAX_W = int(CARD_W * 0.67)
PHOTO_H = CARD_H
BAR_H = 80
BAR_Y = CARD_H - BAR_H
TEXT_X = 100
TEXT_Y = 100
TEXT_BLACK = (30, 30, 30)
TEXT_GRAY = (100, 100, 100)
ACCENT = (0, 172, 168)
BAR_BG = (28, 28, 28)
BAR_TEXT = (255, 255, 255)
FONT_DIR = "/usr/share/fonts"


def find_font(size, bold=False):
    weight = "Bold" if bold else "Regular"
    root = Path(os.environ.get("QINTOPIA_WELCOME_FONT_DIR", FONT_DIR))
    candidates = (
        root / "truetype/noto" / f"NotoSansCJK-{weight}.ttc",
        root / "opentype/noto" / f"NotoSansCJK-{weight}.ttc",
        root / "truetype/noto" / f"NotoSansSC-{weight}.otf",
        root / "truetype/droid/DroidSansFallbackFull.ttf",
    )
    for path in candidates:
        if path.is_file():
            return ImageFont.truetype(str(path), size)
    raise RuntimeError("welcome_card_cjk_font_unavailable")


def wrap_text(draw, text, font, max_width):
    if not text:
        return []
    lines = []
    for para in text.split('\n'):
        if not para:
            lines.append('')
            continue
        current = ''
        for char in para:
            test = current + char
            bbox = draw.textbbox((0, 0), test, font=font)
            if bbox[2] - bbox[0] > max_width:
                if current:
                    lines.append(current)
                current = char
            else:
                current = test
        if current:
            lines.append(current)
    return lines

def text_height(draw, text, font):
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[3] - bbox[1]

def calc_photo_width(photo_path):
    if not photo_path or not os.path.exists(photo_path):
        return PHOTO_MIN_W
    with Image.open(photo_path) as source:
        photo = ImageOps.exif_transpose(source)
        ratio = photo.width / photo.height
    t = (ratio - 0.5) / (1.5 - 0.5)
    t = max(0, min(1, t))
    photo_w = int(PHOTO_MIN_W + t * (PHOTO_MAX_W - PHOTO_MIN_W))
    return photo_w

def generate_card(data, photo_path, output_path):
    photo_w = calc_photo_width(photo_path)
    photo_x = CARD_W - photo_w
    text_max_w = photo_x - TEXT_X - 60
    card = Image.new('RGB', (CARD_W, CARD_H), (255, 255, 255))
    draw = ImageDraw.Draw(card)
    font_name = find_font(80, bold=True)
    font_body = find_font(42, bold=True)
    font_label = find_font(30)
    font_abbrev = find_font(56, bold=True)
    font_bar = find_font(26, bold=True)
    if photo_path and os.path.exists(photo_path):
        with Image.open(photo_path) as source:
            photo = ImageOps.exif_transpose(source).convert('RGB')
        target_ratio = photo_w / PHOTO_H
        src_ratio = photo.width / photo.height
        if src_ratio > target_ratio:
            new_w = int(photo.height * target_ratio)
            left = (photo.width - new_w) // 2
            photo = photo.crop((left, 0, left + new_w, photo.height))
        else:
            new_h = int(photo.width / target_ratio)
            if new_h > photo.height:
                top = 0
            else:
                top = int((photo.height - new_h) * 0.15)
                top = max(0, top)
            photo = photo.crop((0, top, photo.width, top + new_h))
        photo = photo.resize((photo_w, PHOTO_H), Image.Resampling.LANCZOS)
        card.paste(photo, (photo_x, 0))
    available_h = BAR_Y - TEXT_Y
    blocks = []
    hua = data.get('花名', '') or data.get('姓名', '')
    if hua:
        hua_clean = re.sub('[\\U0001F300-\\U0001F9FF\\U00002600-\\U000027BF]', '', hua).strip() or hua
        blocks.append(('花名', hua_clean, 'name'))
    mbti_raw = data.get('星座 或 MBTI', '')
    job_raw = data.get('专业|职业', '')
    combined = mbti_raw + ' ' + job_raw
    mbti_pattern = '(ENTJ|ENFP|ENTP|ENFJ|INTJ|INFP|INTP|INFJ|ESTJ|ESFP|ESTP|ESFJ|ISTJ|ISFP|ISTP|ISFJ)'
    constellation_pattern = '(水瓶座|双鱼座|白羊座|金牛座|双子座|巨蟹座|狮子座|处女座|天秤座|天蝎座|射手座|摩羯座|水瓶|双鱼|白羊|金牛|双子|巨蟹|狮子|处女|天秤|天蝎|射手|摩羯)'
    mbti_found = ''
    match = re.search(mbti_pattern, combined, re.IGNORECASE)
    if match:
        mbti_found = match.group(1).upper()
    constellation_found = ''
    match = re.search(constellation_pattern, combined)
    if match:
        constellation_found = match.group(1)
        short_map = {'水瓶': '水瓶座', '双鱼': '双鱼座', '白羊': '白羊座', '金牛': '金牛座', '双子': '双子座', '巨蟹': '巨蟹座', '狮子': '狮子座', '处女': '处女座', '天秤': '天秤座', '天蝎': '天蝎座', '射手': '射手座', '摩羯': '摩羯座'}
        constellation_found = short_map.get(constellation_found, constellation_found)
    mbti_display = ''
    if mbti_found and constellation_found:
        mbti_display = f'{mbti_found}  {constellation_found}'
    elif mbti_found:
        mbti_display = mbti_found
    elif constellation_found:
        mbti_display = constellation_found
    if mbti_display:
        blocks.append(('星座/MBTI', mbti_display, 'mbti'))
    job_clean = job_raw
    job_clean = re.sub(mbti_pattern, '', job_clean, flags=re.IGNORECASE)
    job_clean = re.sub(constellation_pattern, '', job_clean)
    job_clean = re.sub('^[、，,・\\s]+', '', job_clean).strip()
    job_clean = re.sub('\\s+', ' ', job_clean).strip()
    if job_clean:
        blocks.append(('专业/职业', job_clean, 'body'))
    hobbies = data.get('兴趣爱好是', '')
    if hobbies:
        hobby_text = hobbies.replace('、', '・').replace(',', '・').replace('，', '・')
    else:
        hobby_text = ''
    blocks.append(('兴趣爱好', hobby_text, 'body'))
    expectation = data.get('您最期待在社区入住期间获得什么', '')
    if expectation:
        blocks.append(('期待', expectation, 'body'))
    hometown = data.get('你的家乡', '')
    if hometown:
        blocks.append(('家乡', hometown, 'hometown'))
    block_heights = []
    for label, content, btype in blocks:
        if btype == 'name':
            h = text_height(draw, content, font_name)
        elif btype == 'mbti':
            h = 28 + text_height(draw, content, font_body)
        elif btype == 'hometown':
            h = 70
        else:
            lines = wrap_text(draw, content, font_body, text_max_w) if content else []
            h = 28 + max(len(lines), 1) * (text_height(draw, '测', font_body) + 10) if content else 28
        block_heights.append(h)
    total_content_h = sum(block_heights)
    n_blocks = len(blocks)
    remaining = available_h - total_content_h
    gap = max(40, remaining // n_blocks) if n_blocks > 1 else 40
    y = TEXT_Y
    for i, (label, content, btype) in enumerate(blocks):
        if btype == 'name':
            draw.text((TEXT_X, y), content, fill=TEXT_BLACK, font=font_name)
            y += block_heights[i] + gap
        elif btype == 'mbti':
            draw.text((TEXT_X, y), label, fill=TEXT_GRAY, font=font_label)
            y += 34
            draw.text((TEXT_X, y), content, fill=ACCENT, font=font_body)
            y += text_height(draw, content, font_body) + gap
        elif btype == 'hometown':
            draw.text((TEXT_X, y), label, fill=TEXT_GRAY, font=font_label)
            y += 38
            abbrev = content
            if abbrev:
                box_size = 130
                ab_bbox = draw.textbbox((0, 0), abbrev, font=font_abbrev)
                ab_tw = ab_bbox[2] - ab_bbox[0]
                ab_th = ab_bbox[3] - ab_bbox[1]
                box_w = max(130, ab_tw + 60)
                text_x = TEXT_X + (box_w - ab_tw) // 2
                text_y = y + (box_size - ab_th) // 2 - 4
                draw.rounded_rectangle([(TEXT_X, y), (TEXT_X + box_w, y + box_size)], radius=12, fill=ACCENT)
                draw.text((text_x, text_y), abbrev, fill=(255, 255, 255), font=font_abbrev)
                y += box_size + gap
            else:
                draw.text((TEXT_X, y), content, fill=TEXT_BLACK, font=font_body)
                y += text_height(draw, content, font_body) + gap
        else:
            draw.text((TEXT_X, y), label, fill=TEXT_GRAY, font=font_label)
            y += 34
            if content:
                lines = wrap_text(draw, content, font_body, text_max_w)
                for line in lines[:3]:
                    draw.text((TEXT_X, y), line, fill=TEXT_BLACK, font=font_body)
                    y += text_height(draw, line, font_body) + 10
            y += gap - 10
    draw.rectangle([(0, BAR_Y), (CARD_W, CARD_H)], fill=BAR_BG)
    bar_text = 'Qintopia  ·  秦托邦'
    bar_bbox = draw.textbbox((0, 0), bar_text, font=font_bar)
    bar_w = bar_bbox[2] - bar_bbox[0]
    bar_h = bar_bbox[3] - bar_bbox[1]
    draw.text(((CARD_W - bar_w) // 2, BAR_Y + (BAR_H - bar_h) // 2), bar_text, fill=BAR_TEXT, font=font_bar)
    card.save(output_path, 'PNG', quality=95)
    return output_path
