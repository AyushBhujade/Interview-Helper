import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from app.login import LoginDialog
from app.theme import light_palette
from app.ui import MainWindow


def main() -> int:
    load_dotenv(Path(__file__).with_name(".env.local"))
    load_dotenv(Path(__file__).with_name(".env"))
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setPalette(light_palette())
    password = os.environ.get("APP_LOGIN_PASSWORD")
    if not password:
        QMessageBox.critical(
            None, "Login configuration", "Set APP_LOGIN_PASSWORD in .env or .env.local."
        )
        return 1
    login = LoginDialog(password)
    if login.exec() != QDialog.Accepted:
        return 0
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
