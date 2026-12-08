from PySide6.QtWidgets import QMessageBox
from language import tr


def confirm_repeat(parent, call, band, mode, logging=False):
    message = tr("Сегодня по UTC в журнале уже есть связь с {call} на {band} ({mode}).").format(
        call=call, band=band, mode=mode
    )
    box = QMessageBox(parent)
    box.setWindowTitle(tr("Повторная связь"))
    box.setText(message)
    accept = box.addButton(
        tr("Записать повтор") if logging else tr("Вызвать ещё раз"),
        QMessageBox.ButtonRole.AcceptRole,
    )
    cancel = box.addButton(tr("Отмена"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    box.setEscapeButton(cancel)
    box.exec()
    return box.clickedButton() is accept
