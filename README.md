# MoodMate прототип (Streamlit)

## Анх удаа ажиллуулах
```powershell
pip install -r requirements.txt
python data/make_data.py
python -m streamlit run app.py
```
Үндсэн хаяг: http://localhost:8501

## PythonAnywhere-д бэлтгэх

PythonAnywhere-ийн энгийн web app нь WSGI хэрэглэдэг тул Streamlit зэрэг
WebSocket/server process шаардсан аппыг шууд стандарт web app-р хостлодоггүй.
PythonAnywhere account нь:

- Streamlit серверийг өөр `always-on` process болгох боломжтой;
- 8501 болон бусад аппын портыг вебийн 80/443 хаяг руу холбосон reverse proxy;
- эдгээр тохиргооны account болон тарифын хязгаар

зэрэг дэмжлэгтэй эсэхийг шалгах ёстой. Сайтын дэвсгэрт байгаа account/no
credentials-ээр бид серверт нэвтрэх эсвэл аппыг publish хийж чадахгүй.

PythonAnywhere-д app files-г байрлуулсны дараа Bash console дээр:

```bash
cd ~/moodmate_app
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python data/make_data.py
```

Streamlit server-ийг шалгах үед:

```bash
streamlit run app.py \
  --server.address=127.0.0.1 \
  --server.port=8501 \
  --server.headless=true
```

Тарилгын өмнө `requirements.txt` болон өгөгдлийн файлуудыг оруулсан, write-даа
хандах правааг тайлбарласан дагагдаж хүрэх боломжтой account дээр `Nginx`/тунель
төлөвлөгөөг администратортой холбох шаардлагатай.

## PythonAnywhere Free account-д Flask/WSGI deploy

Free account-д Streamlit хэрэглэх боломжгүй. Ижил үндсэн login, moodcheck,
сэтгэл зүйчийн dashboard болон algorithm pages-ийг Flask/WSGI хувилбарт оруулсан.

PythonAnywhere Bash console:

```bash
cd ~
git clone <repo-url> moodmate_app
cd moodmate_app
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python data/make_data.py
```

PythonAnywhere Web tab дээр **Add a new web app** → **Manual configuration** сонгон
WSGI configuration file-д дараахыг бичнэ:

```python
import sys

sys.path.insert(0, "/home/Essa98/moodmate_app")

from wsgi import application
```

Virtualenv талбарт `/home/Essa98/moodmate_app/.venv`-ийг сонгоно.
Secret key тохируулахын тулд хуудасны хандалтын баталгаажуулалтыг аюулгүй болгох
зорилгоор WSGI file-д environment variable өгөх эсвэл `/var`/`secrets` орчинд
`MOODMATE_SECRET_KEY`-ийг тохируулна.

## Демо дансууд
Бүх нууц үг: `demo1234`

| Дүр | Нэвтрэх нэр | Хандах эрх |
|---|---|---|
| Сурагч | `s01`–`s60` | Зөвхөн өөрийн moodcheck, 60 сурагчийн дотроос өөрийн бүртгэл |
| Сэтгэл зүйч | `p1` | Сургуулийн №1-ийн 30 сурагч |
| Сэтгэл зүйч | `p2` | Сургуулийн №2-ийн 30 сурагч |

## Өгөгдөл
- 2 сургууль
- Сургууль бүрт 3 анги: 7А, 9Б, 11В
- Анги бүрт 2 бүлэг: A, Б
- Нийт 60 зохиомол сурагч, 28 хоногийн moodcheck бүртгэл

## Файлууд
| Файл | Үүрэг |
|---|---|
| app.py | Нэвтрэлт ба role-д суурилсан navigation |
| auth.py | UTF-8 users.csv уншилт, PBKDF2-SHA256 нууц үг баталгаажуулалт |
| styles.py | Нэг дор хадгалагдсан Streamlit CSS/theme |
| logic.py | Өөрчлөлт илрүүлэх логик, өгөгдлийн ачаалалт/хадгалалт |
| feelings.py | Мэдрэмжийн хүрдний тайлбар, зөвлөмж |
| advice.py | Тусламжийн ерөнхий мессеж |
| data/make_data.py | Зохиомол 60 сурагч, users.csv, 28 хоногийн өгөгдөл |
| data/users.csv | Зохиомол хэрэглэгч, salt, password_hash |
| data/students.csv | Зохиомол сурагчийн бүртгэл ба moodcheck |
| data/ground_truth.csv | planted-ground truth |
| avatar_component.py | Мууди дээр хэрэгслийг чирж тавих Streamlit компонент |
| components/avatar_customizer/index.html | Чирж тавих customization UI |
| data/avatar_customizations.json | Сурагчдын хадгалсан Муудиных нь төрхийн тохиргоо (анх өөрчлөлт хийхэд үүснэ) |
| views/student.py | 6 үндсэн мэдрэмж сонгох moodcheck, бүртгэлийн урамшуулал, тусдаа тайлбар/зөвлөгөөний дэлгэц |
| views/breathing.py | Муудитай хамт 4–4–4 хэмнэлээр амьсгал хийх тайвшрах дасгал |
| views/sleep.py | Аппын сессэд л хадгалагдах нойрны эргэцүүлэл ба насанд тохирсон дадлууд |
| components/breathing_guide/index.html | Муудитай хамт 4–4–4 амьсгалын таймер |
| views/psychologist.py | Сургууль/анги/бүлэг/сурагчаар шүүлтүүртэй админ dashboard |
| views/algorithm_check.py | Recall/precision алгоритмын шалгалт |

## Дүрмийн товч
Сурагч бүрийн сүүлийн 7 хоногийн дундажийг өөрийнх нь өмнөх мэдээллийн дундажтай харьцуулна.
Босго болон planted-ground truth файл хэвээр байна.

Сурагч мэдрэмжийн картыг Мууди дээр нь дарж сонгоно; давхар тусдаа товч харагдахгүй.
Мэдрэмжээ бүртгүүлсний дараа урамшуулсан баталгаажуулалт, тусдаа тайлбар/зөвлөгөө,
мөн “Ок”, “Зөвлөгөөг туршаад үзье”, “Сэтгэл зүйчтэй ярилцмаар байна” гэсэн сонголтууд гарна.

Сурагчид хэрэгслийг Мууди дээрээ чирэхэд зориулалтын байрлалд автоматаар тааруулж,
сонгосон хэрэгслийг яг ижил SVG дүрслэлээр preview болон Мууди дээр харуулна.
Нүдний шил эхнээсээ нээлттэй;
3, 7, 14, 30 өөр өдөр мэдрэмжээ бүртгүүлэхэд малгай, сагсны өмсгөл, үсний хавчаар,
цүнх болон бусад хэрэгсэл нээгдэж, сонгосон хэрэгслүүд хадгалагдана.

## Анхааруулга
- Энэ нь зөвхөн прототип. Бүх өгөгдөл зохиомол, бодит сурагчийн мэдээлэл агуулаагүй.
- Нэвтрэлт нь demo түвшинийхэн; PBKDF2-SHA256 нь нууц үг хадгалалтын демо, бодит нэвтрүүлэлтэд Supabase Auth/Azure AD зэрэг баталгаажуулалт хэрэгтэй.
- Бодит хэрэглэгчид эцэг эхийн зөвшөөрөл, зөвшөөрөлд суурилсан хандалт, аудит/приват байдлын хяналт шаардлагатай.
- Сэтгэл зүйчийн дүгнэлт нь оношилгоо биш.
