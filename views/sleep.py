from datetime import date
from html import escape

import streamlit as st

from mascot import mascot_img
from styles import inject, render_night_mode_toggle

SLEEP_QUALITY_MOOD = {
    "Маш сайн амарсан": ("joy_big", "#FFB74D"),
    "Сайн амарсан": ("happy", "#7FD1A0"),
    "Дунд зэрэг амарсан": ("calm", "#8FA3C7"),
    "Дутуу амарсан": ("sleepy", "#8EC5F0"),
    "Унтахад бэрхшээлтэй": ("sad_small", "#8EC5F0"),
}

user = st.session_state.get("user")
if not user or user["role"] != "student":
    st.stop()

night_mode = render_night_mode_toggle()
inject(night_mode)

student_id = int(user["student_id"])
history_key = f"sleep_reflections_{student_id}"
history = st.session_state.get(history_key, [])

st.markdown(
    '<section class="mm-wellness-hero">'
    f'{mascot_img("sleepy", "#8EC5F0", 100, "mm-wellness-mascot")}'
'<div><div class="mm-wellness-kicker">Мүүди-тэй хамт · Зөөлөн хэмнэл</div>'
    '<h1>Нойр ба амралт</h1>'
    '<p>Энэ тэмдэглэл өөрийгөө дүгнэхэд бус, амралтаа анзаарахад тусална.</p>'
    '</div></section>',
    unsafe_allow_html=True,
)

st.markdown(
    '<div class="mm-wellness-section">ӨНГӨРСӨН ШӨНӨ ХЭР САЙН АМАРСНАА СОНГООРОЙ</div>',
    unsafe_allow_html=True,
)

quality_key = f"selected_sleep_quality_{student_id}"
with st.container(key="sleep_quality_grid"):
    options = list(SLEEP_QUALITY_MOOD.items())
    for start in range(0, len(options), 2):
        columns = st.columns(2)
        for column, (index, (quality, (expr, color))) in zip(
            columns,
            enumerate(options[start:start + 2], start=start),
        ):
            with column:
                selected = st.session_state.get(quality_key) == quality
                selected_class = " selected" if selected else ""
                st.markdown(
                    f'<div class="mm-sleep-quality-card{selected_class}">'
                    f'{mascot_img(expr, color, 66)}<span>{quality}</span></div>',
                    unsafe_allow_html=True,
                )
                if st.button(
                    quality,
                    key=f"sleep_quality_choice_{index}",
                    width="stretch",
                ):
                    st.session_state[quality_key] = quality
                    st.rerun()

quality = st.session_state.get(quality_key)
with st.form("sleep_reflection_form"):
    routine = st.selectbox(
        "Өнөө орой нэг жижиг дадал сонгоорой (заавал биш)",
        [
            "Алгасах",
            "Унтахаас 30 минутын өмнө дэлгэцээ хойш тавьж үзээрэй",
            "Гэрлээ бүдэг болгож, тайвшруулах зүйл хийх",
            "Маргаашийн бэлтгэлээ урьдчилан хийх",
"4-4-4 амьсгалын дасгал хийх",
        ],
    )
    submitted = st.form_submit_button("Тэмдэглэлээ хадгалах", type="primary")

if submitted:
    if quality not in SLEEP_QUALITY_MOOD:
        st.warning("Хэрэв тэмдэглэхийг хүсвэл эхлээд нэг сонголт хийгээрэй.")
    else:
        entry = {
            "date": date.today().isoformat(),
            "quality": quality,
            "routine": "" if routine == "Алгасах" else routine,
        }
        history = [item for item in history if item["date"] != entry["date"]]
        history.append(entry)
        history = history[-7:]
        st.session_state[history_key] = history
        st.session_state[quality_key] = None
        st.success("Тэмдэглэлээ хадгаллаа. Өөртөө зөөлөн хандаарай.")

st.caption(
    "Тэмдэглэл зөвхөн энэ удаагийн нэвтрэлтийн хугацаанд хадгалагдана. "
    "Унтсан, сэрсэн цаг болон чөлөөт бичвэр хадгалахгүй."
)

if history:
    st.markdown(
        '<div class="mm-wellness-section">ЭНЭ УДААГИЙН ТЭМДЭГЛЭЛҮҮД</div>',
        unsafe_allow_html=True,
    )
    for entry in reversed(history):
        date_text = escape(entry["date"])
        quality_text = escape(
            next(
                (label for label in SLEEP_QUALITY_MOOD if label in entry["quality"]),
                entry["quality"],
            )
        )
        routine_text = (
            f' · Оройн дадал: {escape(entry["routine"])}'
            if entry["routine"]
            else ""
        )
        st.markdown(
            '<div class="mm-sleep-history">'
            f'<strong>{date_text}</strong> · {quality_text}{routine_text}'
            '</div>',
            unsafe_allow_html=True,
        )

st.markdown(
    '<div class="mm-wellness-section">УНТАХЫН ӨМНӨХ ЖИЖИГ ДАДЛУУД</div>',
    unsafe_allow_html=True,
)
tips = [
    ("Дэлгэцээс завсарлага авах", "Унтахаас 30 минутын өмнө дэлгэцээ хойш тавьж үзээрэй."),
    ("Тайван орчин", "Гэрлээ бүдэг болгож, өөрт тайвшрах зүйлээ сонгоорой."),
    ("Өглөөний бэлтгэл", "Цүнх, хувцсаа урьдчилан бэлдэх нь өглөөний яарсан байдлыг багасгаж болно."),
    ("Тусламж хүсэх", "Унтахад бэрхшээл удаан үргэлжилбэл итгэдэг насанд хүрсэн хүн эсвэл сэтгэл зүйчтэй ярилцаарай."),
]
for start in range(0, len(tips), 2):
    columns = st.columns(2)
    for column, (title, description) in zip(columns, tips[start:start + 2]):
        with column:
            st.markdown(
                '<div class="mm-wellness-tip">'
                f'<strong>{title}</strong><p>{description}</p></div>',
                unsafe_allow_html=True,
            )
