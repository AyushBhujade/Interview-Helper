"""Local sign-in dialog."""

import hmac

from PySide6.QtWidgets import QDialog, QFrame, QLabel, QLineEdit, QPushButton, QVBoxLayout

from app.theme import STYLESHEET

LOGIN_ID = "technetics"


class LoginDialog(QDialog):
    def __init__(self, password: str):
        super().__init__()
        self._password = password.encode("utf-8")
        self.setWindowTitle("Sign in")
        self.setObjectName("root")
        self.setFixedWidth(420)
        self.setStyleSheet(
            STYLESHEET
            + """
            QLineEdit {
                background: #ffffff; border: 1px solid #d5dae5;
                border-radius: 8px; padding: 9px;
            }
            QLineEdit:focus { border-color: #4f46e5; }
            QLabel#loginError { color: #b91c1c; }
            """
        )

        title = QLabel("Interview Practice Assistant")
        title.setObjectName("title")
        subtitle = QLabel("Sign in to continue")
        subtitle.setObjectName("subtitle")
        self.id_input = QLineEdit()
        self.id_input.setPlaceholderText("Enter your ID")
        self.id_input.setAccessibleName("ID")
        self.password_input = QLineEdit()
        self.password_input.setPlaceholderText("Enter your password")
        self.password_input.setAccessibleName("Password")
        self.password_input.setEchoMode(QLineEdit.Password)
        self.error = QLabel()
        self.error.setObjectName("loginError")
        self.error.setMinimumHeight(20)
        self.error.setWordWrap(True)
        sign_in = QPushButton("Sign in")
        sign_in.setObjectName("primary")
        sign_in.setDefault(True)
        sign_in.clicked.connect(self._attempt_login)

        card = QFrame()
        card.setObjectName("card")
        form = QVBoxLayout(card)
        form.setContentsMargins(20, 20, 20, 20)
        form.setSpacing(8)
        form.addWidget(QLabel("ID"))
        form.addWidget(self.id_input)
        form.addWidget(QLabel("Password"))
        form.addWidget(self.password_input)
        form.addWidget(self.error)
        form.addWidget(sign_in)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addWidget(card)
        self.id_input.setFocus()

    def _attempt_login(self):
        password_matches = hmac.compare_digest(
            self.password_input.text().encode("utf-8"), self._password
        )
        if self.id_input.text() == LOGIN_ID and password_matches:
            self.password_input.clear()
            self.accept()
            return
        self.password_input.clear()
        self.error.setText("Incorrect ID or password. Try again.")
        self.password_input.setFocus()
