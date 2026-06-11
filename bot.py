import asyncio
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters,
    ConversationHandler
)
from telegram.constants import ParseMode, ChatAction

from config import TELEGRAM_TOKEN
from services.transcriber import transcribe_voice
from services.ai_agent import call_ai, AllProvidersFailedError
from services.db_context import get_past_context, save_report
from services.doc_generator import generate_docx
from prompts.system_prompt import build_system_prompt
from templates.quarterly import QUARTERLY_QUESTIONS
from templates.semi_annual import SEMI_ANNUAL_QUESTIONS
from templates.annual import ANNUAL_QUESTIONS

import json, re, logging, io

# ─── Настройка логирования ───────────────────────────────
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ─── Состояния FSM ───────────────────────────────────────
(
    STATE_MENU,
    STATE_REPORT_TYPE,
    STATE_LISTENING,
    STATE_QUESTIONING,
    STATE_CONFIRMING,
) = range(5)


def _get_message(update: Update):
    """Безопасно достаёт message из update — работает и для message и для callback_query."""
    if update.message:
        return update.message
    if update.callback_query and update.callback_query.message:
        return update.callback_query.message
    return None


# ─── /start ─────────────────────────────────────────────
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    await update.message.reply_text(
        f"*Салом, {user.first_name}!* 👋\n\n"
        "🏥 *Системаи тартиби ҳисоботи ҶҲАТ*\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "Ман ба шумо дар тайёр кардани ҳисоботҳои расмӣ кӯмак мекунам.\n\n"
        "📋 *Имконоти ман:*\n"
        "• Ҳисоботи семоҳа\n"
        "• Ҳисоботи шашмоҳа\n"
        "• Ҳисоботи солона\n\n"
        "🗣 *Шумо метавонед гап занед ба забони:*\n"
        "тоҷикӣ · ӯзбекӣ · русӣ\n\n"
        "📄 *Ҳуҷҷат:* танҳо ба забони тоҷикӣ\n\n"
        "━━━━━━━━━━━━━━━━━━━━━",
        parse_mode=ParseMode.MARKDOWN,
    )
    # Сразу показываем меню без ожидания /menu
    return await cmd_menu(update, ctx)


# ─── /menu ───────────────────────────────────────────────
async def cmd_menu(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [
            InlineKeyboardButton("📋 Ҳисоботи семоҳа",  callback_data="type_quarterly"),
            InlineKeyboardButton("📊 Ҳисоботи шашмоҳа", callback_data="type_semi"),
        ],
        [
            InlineKeyboardButton("📈 Ҳисоботи солона", callback_data="type_annual"),
        ],
        [
            InlineKeyboardButton("📁 Ҳисоботҳои гузашта", callback_data="history"),
            InlineKeyboardButton("ℹ️ Маълумот",           callback_data="info"),
        ],
    ]
    text = (
        "🏥 *Менюи асосӣ*\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "Навъи ҳисоботро интихоб кунед:"
    )
    msg = _get_message(update)
    await msg.reply_text(
        text,
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.MARKDOWN,
    )
    return STATE_REPORT_TYPE


# ─── Выбор типа отчёта ───────────────────────────────────
async def cb_report_type(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    type_map = {
        "type_quarterly": ("quarterly",  "Ҳисоботи семоҳа"),
        "type_semi":      ("semi_annual", "Ҳисоботи шашмоҳа"),
        "type_annual":    ("annual",      "Ҳисоботи солона"),
    }

    if query.data not in type_map:
        return STATE_REPORT_TYPE

    report_type, label = type_map[query.data]
    ctx.user_data["report_type"] = report_type
    ctx.user_data["report_label"] = label
    ctx.user_data["messages"] = []

    await query.edit_message_text(
        f"✅ Интихоб шуд: *{label}*\n\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        "🎤 *Ҳоло фаъолияти давраро тасвир кунед:*\n\n"
        "Паёми овозӣ фиристед ё матн нависед.\n"
        "Шумо метавонед ба *тоҷикӣ, ӯзбекӣ ё русӣ* гап занед.\n\n"
        "💡 _Мисол: чорабиниҳо, кӯмаки иҷтимоӣ, шумораи нафарон, маблағҳо..._",
        parse_mode=ParseMode.MARKDOWN,
    )
    return STATE_LISTENING


# ─── Получение голоса ─────────────────────────────────────
async def handle_voice(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🎙 *Паёми овозии шумо қабул шуд*\n"
        "⏳ Дар ҳоли коркард...",
        parse_mode=ParseMode.MARKDOWN,
    )
    await update.message.chat.send_action(ChatAction.TYPING)

    voice = update.message.voice
    file = await ctx.bot.get_file(voice.file_id)
    ogg_bytes = await file.download_as_bytearray()

    result = await transcribe_voice(bytes(ogg_bytes))
    text = result["text"]
    lang = result["language"]

    lang_flag = {"tg": "🇹🇯 Тоҷикӣ", "uz": "🇺🇿 Ӯзбекӣ", "ru": "🇷🇺 Русӣ"}.get(lang, "🌐 " + lang)

    await update.message.reply_text(
        f"✅ *Матн шинохта шуд* ({lang_flag})\n\n"
        f"_{text}_\n\n"
        "⏳ Таҳлил дар ҷараён...",
        parse_mode=ParseMode.MARKDOWN,
    )

    return await _process_input(update, ctx, text)


# ─── Получение текста ────────────────────────────────────
async def handle_text(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = update.message.text
    if text.startswith("/"):
        return

    await update.message.chat.send_action(ChatAction.TYPING)
    return await _process_input(update, ctx, text)


# ─── Общая обработка через AI ────────────────────────────
async def _process_input(update: Update, ctx: ContextTypes.DEFAULT_TYPE, text: str):
    msg = _get_message(update)
    report_type = ctx.user_data.get("report_type", "quarterly")

    # Добавить в историю диалога
    ctx.user_data["messages"].append({"role": "user", "content": text})

    # Достать контекст из MongoDB
    past_context = await get_past_context(report_type)

    # Выбор шаблона вопросов
    template_map = {
        "quarterly": QUARTERLY_QUESTIONS,
        "semi_annual": SEMI_ANNUAL_QUESTIONS,
        "annual": ANNUAL_QUESTIONS,
    }
    template_questions = template_map.get(report_type, [])

    system = build_system_prompt(report_type, past_context, template_questions)
    conversation = "\n".join([
        f"{'Корманд' if m['role']=='user' else 'Дастёр'}: {m['content']}"
        for m in ctx.user_data["messages"]
    ])

    try:
        await msg.chat.send_action(ChatAction.TYPING)
        ai_response = await call_ai(system, conversation)
    except AllProvidersFailedError as e:
        await msg.reply_text(
            "⚠️ *Хатогӣ*\n\n"
            "Хизматрасонҳои AI муваққатан дастнорасанд.\n"
            "Лутфан баъд аз якчанд дақиқа дубора кӯшиш кунед.",
            parse_mode=ParseMode.MARKDOWN,
        )
        return STATE_LISTENING

    # Проверить — вернул ли AI JSON (готов отчёт) или вопрос
    json_data = _extract_json(ai_response)

    if json_data:
        # AI собрал все данные — показать черновик
        ctx.user_data["report_json"] = json_data
        return await show_draft(update, ctx, json_data)
    else:
        # AI задаёт уточняющий вопрос
        ctx.user_data["messages"].append({"role": "assistant", "content": ai_response})
        await msg.reply_text(
            f"🤖 {ai_response}",
            parse_mode=ParseMode.MARKDOWN,
        )
        return STATE_QUESTIONING


# ─── Показ черновика ─────────────────────────────────────
async def show_draft(update: Update, ctx: ContextTypes.DEFAULT_TYPE, data: dict):
    msg = _get_message(update)

    def esc(s):
        return str(s).replace("_", "\\_") if s else ""

    sections_text = "\n".join([
        f"*{esc(s['number'])}.* {esc(s['text'])}"
        for s in data.get("sections", [])
    ])

    draft_text = (
        "📄 *ЧЕРНОВИК ҲИСОБОТ*\n"
        "━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"📅 *Давра:* {esc(data.get('period_label', ''))}\n"
        f"👤 *Ба:* {esc(data.get('addressee_name', ''))}\n\n"
        f"📝 *Муқаддима:*\n_{esc(data.get('intro_paragraph', ''))}_\n\n"
        f"📌 *Бандҳои асосӣ:*\n{sections_text}\n\n"
        f"💰 *Маблағ:* {esc(data.get('financial_note', ''))}\n\n"
        f"✍️ *Имзо:* {esc(data.get('signatory_name', ''))}\n"
        "━━━━━━━━━━━━━━━━━━━━━"
    )

    keyboard = [
        [
            InlineKeyboardButton("✅ Тасдиқ кардан ва гирифтани ҳуҷҷат", callback_data="confirm"),
        ],
        [
            InlineKeyboardButton("✏️ Тағйир додан",  callback_data="edit"),
            InlineKeyboardButton("🗑 Аз нав",        callback_data="restart"),
        ],
    ]
    await msg.reply_text(
        draft_text,
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.MARKDOWN,
    )
    return STATE_CONFIRMING


# ─── Подтверждение → генерация .docx ─────────────────────
async def cb_confirm(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    await query.edit_message_text(
        "⚙️ *Ҳуҷҷат тайёр карда мешавад...*\n\n"
        "📄 Файли Word тартиб дода мешавад\n"
        "⏳ Лутфан интизор шавед...",
        parse_mode=ParseMode.MARKDOWN,
    )

    report_data = ctx.user_data["report_json"]

    try:
        docx_bytes = await generate_docx(report_data)
    except Exception as e:
        await query.message.reply_text(
            f"⚠️ *Хатогӣ ҳангоми тайёр кардани ҳуҷҷат:*\n`{e}`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return STATE_CONFIRMING

    # Сохранить в MongoDB
    await save_report(report_data)

    # Отправить файл
    filename = f"Ҳисобот_{report_data.get('period_label', 'report').replace(' ', '_')}.docx"
    doc_io = io.BytesIO(docx_bytes)
    doc_io.name = filename
    await query.message.reply_document(
        document=doc_io,
        filename=filename,
        caption=(
            "✅ *Ҳисобот омода шуд!*\n\n"
            f"📋 {report_data.get('period_label', '')}\n"
            f"📅 {report_data.get('signatory_date', '')}\n\n"
            "Ҳуҷҷат дар пойгоҳи додаҳо сабт шуд. 🗄\n\n"
            "Барои ҳисоботи нав /menu -ро пахш кунед."
        ),
        parse_mode=ParseMode.MARKDOWN,
    )

    ctx.user_data.clear()
    return STATE_MENU


# ─── Редактирование ──────────────────────────────────────
async def cb_edit(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text(
        "✏️ *Тағйиротро нависед ё бигӯед:*\n\n"
        "_Мисол: «Шумораи волонтёрон 6 нафар буд, на 4»_",
        parse_mode=ParseMode.MARKDOWN,
    )
    return STATE_QUESTIONING


# ─── Перезапуск ──────────────────────────────────────────
async def cb_restart(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    ctx.user_data.clear()
    await query.edit_message_text(
        "🔄 Аз нав оғоз шуд.\n\n"
        "Барои интихоби навъи ҳисобот /menu -ро пахш кунед."
    )
    return STATE_MENU


# ─── История отчётов ─────────────────────────────────────
async def cb_history(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    from services.db_context import get_recent_reports
    reports = await get_recent_reports(limit=5)

    if not reports:
        await query.edit_message_text("📁 Ҳисоботҳо ёфт нашуданд.")
        return STATE_MENU

    text = "📁 *Ҳисоботҳои охирин:*\n━━━━━━━━━━━━━━━━━━━━━\n"
    keyboard = []

    for r in reports:
        type_icon = {"quarterly": "📋", "semi_annual": "📊", "annual": "📈"}.get(r["type"], "📄")
        label = f"{type_icon} {r['period_label']} ({r['date_created'][:10]})"
        keyboard.append([InlineKeyboardButton(label, callback_data=f"dl_{r['_id']}")])

    keyboard.append([InlineKeyboardButton("🔙 Ба ақиб", callback_data="restart")])

    await query.edit_message_text(
        text,
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode=ParseMode.MARKDOWN,
    )
    return STATE_MENU


# ─── Скачивание из истории ───────────────────────────────
async def cb_download_report(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    report_id = query.data.replace("dl_", "")
    from services.db_context import get_report_by_id
    report = await get_report_by_id(report_id)

    if not report or "raw_data" not in report:
        await query.message.reply_text("⚠️ Файл ёфт нашуд ё маълумоти кӯҳна аст.")
        return STATE_MENU

    await query.message.chat.send_action(ChatAction.UPLOAD_DOCUMENT)
    report_data = report["raw_data"]

    try:
        docx_bytes = await generate_docx(report_data)
        filename = f"Ҳисобот_{report_data.get('period_label', 'report').replace(' ', '_')}.docx"
        doc_io = io.BytesIO(docx_bytes)
        doc_io.name = filename

        await query.message.reply_document(
            document=doc_io,
            filename=filename,
            caption=f"✅ Ҳисоботи барқароршуда:\n📋 {report_data.get('period_label', '')}",
        )
    except Exception as e:
        logger.error(f"Redownload failed: {e}")
        await query.message.reply_text("⚠️ Хатогӣ ҳангоми барқарорсозии файл.")

    return STATE_MENU


# ─── Утилита: извлечь JSON из ответа AI ──────────────────
def _extract_json(text: str) -> dict | None:
    try:
        # Убираем thinking теги (Cerebras/Gemini)
        text = re.sub(r"<\|think\|>[\s\S]*?<\|think\|>", "", text)
        text = re.sub(r"<thinking>[\s\S]*?</thinking>", "", text)
        text = re.sub(r"<thinking>[\s\S]*", "", text)

        # Убираем Markdown блоки если есть
        clean_text = re.sub(r"```(?:json)?\n?([\s\S]+?)\n?```", r"\1", text).strip()

        # Ищем JSON объект
        match = re.search(r"\{[\s\S]+\}", clean_text)
        if match:
            return json.loads(match.group())
    except Exception as e:
        logger.error(f"JSON extraction failed: {e}")
    return None


# ─── Запуск ──────────────────────────────────────────────
def main():
    app = Application.builder().token(TELEGRAM_TOKEN).concurrent_updates(True).build()
    logger.info("Bot starting...")

    conv = ConversationHandler(
        entry_points=[CommandHandler("start", cmd_start)],
        states={
            STATE_MENU: [
                CommandHandler("menu", cmd_menu),
                CallbackQueryHandler(cb_history,         pattern="^history$"),
                CallbackQueryHandler(cb_download_report, pattern="^dl_"),
                CallbackQueryHandler(cb_restart,         pattern="^restart$"),
            ],
            STATE_REPORT_TYPE: [
                CallbackQueryHandler(cb_report_type, pattern="^type_"),
                CallbackQueryHandler(cb_history,     pattern="^history$"),
            ],
            STATE_LISTENING: [
                MessageHandler(filters.VOICE, handle_voice),
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text),
            ],
            STATE_QUESTIONING: [
                MessageHandler(filters.VOICE, handle_voice),
                MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text),
            ],
            STATE_CONFIRMING: [
                CallbackQueryHandler(cb_confirm, pattern="^confirm$"),
                CallbackQueryHandler(cb_edit,    pattern="^edit$"),
                CallbackQueryHandler(cb_restart, pattern="^restart$"),
            ],
        },
        fallbacks=[CommandHandler("menu", cmd_menu)],
        allow_reentry=True,
    )

    app.add_handler(conv)
    print("🤖 Bot started...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
