import os
import pytesseract
from PIL import Image
import sys

# Pfad zu Tesseract (nur Windows, anpassen falls nötig)
pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'

# Ordnerpfad
folder_path = r'C:\Users\dietmar\Desktop\WSJTX Skript\flags'

# Alle PNG-Dateien durchgehen
for filename in os.listdir(folder_path):
    if filename.lower().endswith('.png'):
        img_path = os.path.join(folder_path, filename)
        try:
            # Bild öffnen und Text extrahieren
            img = Image.open(img_path)
            text = pytesseract.image_to_string(img, lang='eng')  # 'deu' für Deutsch
            text = text.strip()
            
            if text:
                print(f"{filename}: {text}")
            else:
                print(f"{filename}: Kein Text gefunden")
                
        except Exception as e:
            print(f"Fehler bei {filename}: {e}")