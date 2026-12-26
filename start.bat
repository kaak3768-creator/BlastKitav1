@echo off
cd /d "%~dp0"
echo ======================================
echo          BLASTKITA WEBSITE
echo ======================================
if not exist .env (
  echo File .env belum ada.
  echo Salin .env.example menjadi .env lalu isi konfigurasi.
  pause
  exit /b 1
)
if not exist venv\Scripts\python.exe (
  echo Membuat virtual environment...
  py -3 -m venv venv
)
call venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
python app.py
pause
