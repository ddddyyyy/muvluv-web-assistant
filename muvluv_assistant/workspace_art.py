"""Scene headers shared by the desktop workspace and its scheme library."""

from PySide6.QtCore import QPointF, QRectF, Qt, QStandardPaths, QUrl, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap, QPolygonF
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkDiskCache, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget


SCENES = {"campus": "world_02.webp", "maze": "world_03.webp", "training": "world_04.webp"}


class SceneArt(QNetworkAccessManager):
    changed = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.images = {}

    def load(self):
        cache = QNetworkDiskCache(self)
        cache.setCacheDirectory(QStandardPaths.writableLocation(QStandardPaths.CacheLocation) + "/scenes")
        self.setCache(cache)
        for scene, filename in SCENES.items():
            request = QNetworkRequest(QUrl("https://muvluv-girls-garden.com/img/" + filename))
            request.setTransferTimeout(10000)
            request.setAttribute(QNetworkRequest.CacheLoadControlAttribute, QNetworkRequest.PreferCache)
            reply = self.get(request)
            reply.finished.connect(lambda key=scene, result=reply: self.receive(key, result))

    def receive(self, key, reply):
        pixmap = QPixmap()
        if reply.error() == QNetworkReply.NoError and pixmap.loadFromData(reply.readAll()):
            self.images[key] = pixmap
            self.changed.emit()
        reply.deleteLater()


class SceneHeader(QWidget):
    def __init__(self, art):
        super().__init__()
        self.art = art
        self.scene = "campus"
        self.setFixedHeight(120)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 8, 10, 8)
        layout.setSpacing(0)
        self.context = QLabel()
        self.context.setObjectName("muted")
        self.context.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.english = QLabel()
        self.english.setObjectName("sceneEnglish")
        self.title = QLabel()
        self.title.setObjectName("title")
        for widget in (self.context, self.english, self.title):
            widget.setTextFormat(Qt.PlainText)
            layout.addWidget(widget)
        self.art.changed.connect(self.update)

    def set_context(self, context):
        self.context.setToolTip(context)
        width = max(0, int(self.width() * .47) - 24)
        self.context.setText(self.context.fontMetrics().elidedText(context, Qt.ElideRight, width))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.set_context(self.context.toolTip())

    def set_page(self, title, english, scene):
        self.scene = scene
        self.title.setText(title)
        self.english.setText(english)
        self.update()

    def paintEvent(self, event):
        w, h = self.width(), self.height()
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        gradient = QLinearGradient(0, 0, w, h)
        gradient.setColorAt(0, QColor("#b3ddec"))
        gradient.setColorAt(1, QColor("#253879"))
        painter.fillRect(self.rect(), gradient)
        art_rect = QRectF(w * .47, 0, w * .53, h)
        image = self.art.images.get(self.scene)
        if image is not None:
            scale = max(art_rect.width() / image.width(), h / image.height())
            sw, sh = art_rect.width() / scale, h / scale
            source = QRectF((image.width() - sw) / 2, (image.height() - sh) * .57, sw, sh)
            painter.drawPixmap(art_rect, image, source)
        painter.setPen(Qt.NoPen)
        for offset, color in ((12, "#0096ff"), (0, "#ffffff")):
            painter.setBrush(QColor(color))
            painter.drawPolygon(QPolygonF([QPointF(0, 0), QPointF(w * .58 + offset, 0),
                                           QPointF(w * .47 + offset, h), QPointF(0, h)]))
