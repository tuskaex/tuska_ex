#include "ui/MarketToolWindows.h"
#include "ui/Theme.h"
#include <QDate>
#include <QFontMetrics>
#include <QGridLayout>
#include <QHeaderView>
#include <QLabel>
#include <QMenu>
#include <QPainter>
#include <QPainterPath>
#include <QPushButton>
#include <QTableWidget>
#include <QTimeZone>
#include <QVBoxLayout>
#include <algorithm>
#include <cmath>

namespace {

// Trading-server time (New York + 7 h), the clock MT4 shows. The same rule as
// Market Watch's, kept here so these windows read the same time it does.
QDateTime serverTime(const QDateTime& when) {
    const QDateTime utc = when.toUTC();
    const int y = utc.date().year();
    auto nthSunday = [](int year, int month, int n) {
        QDate d(year, month, 1);
        d = d.addDays((7 - d.dayOfWeek()) % 7);
        return d.addDays(7 * (n - 1));
    };
    const QDateTime dstStart(nthSunday(y, 3, 2), QTime(7, 0), QTimeZone::UTC);
    const QDateTime dstEnd(nthSunday(y, 11, 1), QTime(6, 0), QTimeZone::UTC);
    return utc.addSecs(((utc >= dstStart && utc < dstEnd) ? 3 : 2) * 3600);
}

QString clockOf(const QDateTime& t) {
    return t.isValid() ? serverTime(t).time().toString("HH:mm:ss") : QStringLiteral("—");
}

QString price(double v, int digits) {
    return v > 0.0 ? QString::number(v, 'f', digits) : QStringLiteral("—");
}

// Spread in points (one point = the last digit of the price), as MT4 shows it.
QString points(double bid, double ask, int digits) {
    if (!(bid > 0.0) || !(ask > 0.0)) return QStringLiteral("—");
    return QString::number(qRound64((ask - bid) * std::pow(10.0, digits)));
}

}  // namespace

// ── Tick Chart ──────────────────────────────────────────────────────────────

TickChartWindow::TickChartWindow(const QString& symbol, int digits, QWidget* parent)
    : QWidget(parent, Qt::Tool), m_symbol(symbol), m_digits(digits) {
    setAttribute(Qt::WA_DeleteOnClose);
    setWindowTitle(tr("%1, Tick Chart").arg(symbol));
    resize(560, 320);
    setMinimumSize(320, 180);
    connect(Theme::notifier(), &Theme::Notifier::changed, this, [this]() { update(); });
}

void TickChartWindow::updateQuote(const Quote& q) {
    if (q.symbol != m_symbol || !(q.bid > 0.0) || !(q.ask > 0.0)) return;
    // A repeat of the last price is not a new tick.
    if (!m_ticks.isEmpty() && m_ticks.last().bid == q.bid && m_ticks.last().ask == q.ask)
        return;
    m_ticks.append({q.bid, q.ask, q.timestamp});
    if (m_ticks.size() > kMaxTicks) m_ticks.remove(0, m_ticks.size() - kMaxTicks);
    update();
}

void TickChartWindow::paintEvent(QPaintEvent*) {
    const auto& c = Theme::p();
    QPainter p(this);
    p.fillRect(rect(), QColor(c.chartBg.isEmpty() ? c.tableBg : c.chartBg));
    p.setFont(Theme::tableFont());
    const QFontMetrics fm(p.font());
    const QColor text(c.text), muted(c.muted), grid(c.border);
    const QColor bidCol(c.accent), askCol(c.down);

    const Tick* last = m_ticks.isEmpty() ? nullptr : &m_ticks.last();
    // Header: symbol, last Bid / Ask and the time of the last tick.
    p.setPen(text);
    QString head = m_symbol;
    if (last) {
        head += QStringLiteral("   Bid %1   Ask %2   %3")
                    .arg(price(last->bid, m_digits), price(last->ask, m_digits),
                         clockOf(last->time));
    }
    p.drawText(QRect(8, 4, width() - 16, fm.height() + 4), Qt::AlignLeft | Qt::AlignVCenter, head);

    if (m_ticks.size() < 2) {
        p.setPen(muted);
        p.drawText(rect(), Qt::AlignCenter, tr("Waiting for ticks…"));
        return;
    }

    // The newest ticks that fit at two pixels a step.
    const int axisW = fm.horizontalAdvance(price(last->ask * 10.0, m_digits)) + 16;
    const QRect plot = rect().adjusted(8, fm.height() + 14, -axisW, -10);
    if (plot.width() < 20 || plot.height() < 20) return;
    const int fit = qMax(2, plot.width() / 2);
    const int first = qMax(0, int(m_ticks.size()) - fit);
    const int n = int(m_ticks.size()) - first;

    double lo = m_ticks[first].bid, hi = m_ticks[first].ask;
    for (int i = first; i < m_ticks.size(); ++i) {
        lo = qMin(lo, qMin(m_ticks[i].bid, m_ticks[i].ask));
        hi = qMax(hi, qMax(m_ticks[i].bid, m_ticks[i].ask));
    }
    const double pt = std::pow(10.0, -m_digits);
    const double pad = qMax((hi - lo) * 0.08, pt * 5);
    lo -= pad; hi += pad;
    auto yOf = [&](double v) { return plot.bottom() - (v - lo) / (hi - lo) * plot.height(); };
    auto xOf = [&](int i) { return plot.left() + (n > 1 ? double(i - first) / (n - 1) : 0.0) * plot.width(); };

    // Price grid with labels on the right, as MT4 lays the scale out.
    p.setPen(QPen(grid, 1, Qt::DotLine));
    for (int k = 0; k <= 4; ++k) {
        const double v = lo + (hi - lo) * k / 4.0;
        const int y = int(yOf(v));
        p.drawLine(plot.left(), y, plot.right(), y);
        p.save();
        p.setPen(muted);
        p.drawText(QRect(plot.right() + 6, y - fm.height() / 2, axisW - 6, fm.height()),
                   Qt::AlignLeft | Qt::AlignVCenter, price(v, m_digits));
        p.restore();
    }

    p.setRenderHint(QPainter::Antialiasing, true);
    for (int side = 0; side < 2; ++side) {
        QPainterPath path;
        for (int i = first; i < m_ticks.size(); ++i) {
            const double v = side == 0 ? m_ticks[i].bid : m_ticks[i].ask;
            const QPointF pt2(xOf(i), yOf(v));
            if (i == first) path.moveTo(pt2); else path.lineTo(pt2);
        }
        p.setPen(QPen(side == 0 ? bidCol : askCol, 1.4));
        p.drawPath(path);
    }
    p.setRenderHint(QPainter::Antialiasing, false);

    // The last Bid and Ask, tagged on the scale. Pushed apart when the spread
    // is narrower than a label, Ask above and Bid below, so both stay legible.
    const int tagH = fm.height() + 2;
    int yBid = int(yOf(last->bid)), yAsk = int(yOf(last->ask));
    if (yBid - yAsk < tagH) {
        const int mid = (yBid + yAsk) / 2;
        yAsk = mid - tagH / 2 - 1;
        yBid = yAsk + tagH + 1;
    }
    for (int side = 0; side < 2; ++side) {
        const double v = side == 0 ? last->bid : last->ask;
        const QColor col = side == 0 ? bidCol : askCol;
        const int y = side == 0 ? yBid : yAsk;
        const QRect tag(plot.right() + 2, y - tagH / 2, axisW - 4, tagH);
        p.fillRect(tag, col);
        p.setPen(Qt::white);
        p.drawText(tag.adjusted(4, 0, 0, 0), Qt::AlignLeft | Qt::AlignVCenter, price(v, m_digits));
    }
}

// ── Depth Of Market ─────────────────────────────────────────────────────────

DepthOfMarketWindow::DepthOfMarketWindow(const QString& symbol, int digits, QWidget* parent)
    : QWidget(parent, Qt::Tool), m_symbol(symbol), m_digits(digits) {
    setAttribute(Qt::WA_DeleteOnClose);
    setWindowTitle(tr("%1, Depth Of Market").arg(symbol));
    setMinimumWidth(300);

    m_askCaption = new QLabel(tr("Ask (Buy)"));
    m_bidCaption = new QLabel(tr("Bid (Sell)"));
    m_askPrice = new QLabel(QStringLiteral("—"));
    m_bidPrice = new QLabel(QStringLiteral("—"));
    m_spread = new QLabel;
    m_time = new QLabel;
    for (QLabel* l : {m_askPrice, m_bidPrice}) l->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
    m_note = new QLabel(tr("Level 1: the best bid and ask the liquidity provider streams for %1. "
                           "Deeper price levels are not sent to the platform.").arg(symbol));
    m_note->setWordWrap(true);

    auto* order = new QPushButton(tr("New Order  (F9)"));
    order->setCursor(Qt::PointingHandCursor);
    connect(order, &QPushButton::clicked, this, [this]() { emit newOrderRequested(m_symbol); });

    auto* book = new QGridLayout;
    book->setHorizontalSpacing(16);
    book->setVerticalSpacing(6);
    book->addWidget(m_askCaption, 0, 0);
    book->addWidget(m_askPrice,   0, 1);
    book->addWidget(m_spread,     1, 0, 1, 2, Qt::AlignCenter);
    book->addWidget(m_bidCaption, 2, 0);
    book->addWidget(m_bidPrice,   2, 1);

    auto* lay = new QVBoxLayout(this);
    lay->setContentsMargins(12, 12, 12, 12);
    lay->setSpacing(10);
    lay->addLayout(book);
    lay->addWidget(m_time);
    lay->addWidget(m_note);
    lay->addWidget(order);

    applyTheme();
    connect(Theme::notifier(), &Theme::Notifier::changed, this, &DepthOfMarketWindow::applyTheme);
    m_spread->setText(tr("Spread: —"));
    m_time->setText(tr("Last tick: —"));
}

void DepthOfMarketWindow::applyTheme() {
    const auto& c = Theme::p();
    setStyleSheet(QStringLiteral("background:%1; color:%2;").arg(c.panel, c.text));
    QFont big = Theme::tableFont();
    big.setPixelSize(qMax(18, big.pixelSize() * 2));
    big.setBold(true);
    m_askPrice->setFont(big);
    m_bidPrice->setFont(big);
    m_askPrice->setStyleSheet(QStringLiteral("color:%1;").arg(c.down));
    m_bidPrice->setStyleSheet(QStringLiteral("color:%1;").arg(c.accent));
    m_note->setStyleSheet(QStringLiteral("color:%1;").arg(c.muted));
    m_time->setStyleSheet(QStringLiteral("color:%1;").arg(c.muted));
}

void DepthOfMarketWindow::updateQuote(const Quote& q) {
    if (q.symbol != m_symbol || !(q.bid > 0.0) || !(q.ask > 0.0)) return;
    m_askPrice->setText(price(q.ask, m_digits));
    m_bidPrice->setText(price(q.bid, m_digits));
    m_spread->setText(tr("Spread: %1 points").arg(points(q.bid, q.ask, m_digits)));
    m_time->setText(tr("Last tick: %1 (server time)").arg(clockOf(q.timestamp)));
    m_lastBid = q.bid;
}

// ── Popup Prices ────────────────────────────────────────────────────────────

PopupPricesWindow::PopupPricesWindow(QWidget* parent)
    : QWidget(parent, Qt::Tool | Qt::WindowStaysOnTopHint) {
    setAttribute(Qt::WA_DeleteOnClose);
    setWindowTitle(tr("Popup Prices"));

    m_table = new QTableWidget(0, 7);
    m_table->setHorizontalHeaderLabels({tr("Symbol"), tr("Bid"), tr("Ask"), tr("Spread"),
                                        tr("High"), tr("Low"), tr("Time")});
    m_table->verticalHeader()->setVisible(false);
    m_table->setEditTriggers(QAbstractItemView::NoEditTriggers);
    m_table->setSelectionBehavior(QAbstractItemView::SelectRows);
    m_table->setSelectionMode(QAbstractItemView::SingleSelection);
    m_table->horizontalHeader()->setSectionResizeMode(QHeaderView::ResizeToContents);
    m_table->setContextMenuPolicy(Qt::CustomContextMenu);
    connect(m_table, &QTableWidget::customContextMenuRequested, this, &PopupPricesWindow::openMenu);

    auto* lay = new QVBoxLayout(this);
    lay->setContentsMargins(0, 0, 0, 0);
    lay->addWidget(m_table);

    applyTheme();
    connect(Theme::notifier(), &Theme::Notifier::changed, this, &PopupPricesWindow::applyTheme);
    resize(560, 120);
}

void PopupPricesWindow::applyTheme() {
    QFont big = Theme::tableFont();
    big.setPixelSize(qMax(16, int(big.pixelSize() * 1.5)));
    big.setBold(true);
    m_table->setFont(big);
    m_table->verticalHeader()->setDefaultSectionSize(QFontMetrics(big).height() + 10);
}

int PopupPricesWindow::rowOf(const QString& symbol) const {
    for (int r = 0; r < m_table->rowCount(); ++r)
        if (m_table->item(r, 0) && m_table->item(r, 0)->text() == symbol) return r;
    return -1;
}

void PopupPricesWindow::addSymbol(const QString& symbol, int digits, const Quote& last) {
    if (symbol.isEmpty()) return;
    if (!m_rows.contains(symbol)) {
        const int r = m_table->rowCount();
        m_table->insertRow(r);
        m_table->setItem(r, 0, new QTableWidgetItem(symbol));
        for (int col = 1; col < m_table->columnCount(); ++col) {
            auto* it = new QTableWidgetItem(QStringLiteral("—"));
            it->setTextAlignment(Qt::AlignRight | Qt::AlignVCenter);
            m_table->setItem(r, col, it);
        }
        Row row;
        row.digits = digits;
        m_rows.insert(symbol, row);
        // Tall enough for every row, up to a point; past that it scrolls.
        const int h = m_table->horizontalHeader()->height()
                    + m_table->verticalHeader()->defaultSectionSize() * qMin(m_table->rowCount(), 12) + 6;
        resize(width(), h);
    }
    if (last.valid || last.bid > 0.0) updateQuote(last);
}

void PopupPricesWindow::removeSymbol(const QString& symbol) {
    const int r = rowOf(symbol);
    if (r >= 0) m_table->removeRow(r);
    m_rows.remove(symbol);
    if (m_rows.isEmpty()) close();
}

void PopupPricesWindow::setOnTop(bool on) {
    m_onTop = on;
    setWindowFlag(Qt::WindowStaysOnTopHint, on);
    show();   // changing a window flag hides the window until it is shown again
}

void PopupPricesWindow::updateQuote(const Quote& q) {
    auto it = m_rows.find(q.symbol);
    if (it == m_rows.end() || !(q.bid > 0.0)) return;
    const int r = rowOf(q.symbol);
    if (r < 0) return;
    const auto& c = Theme::p();
    Row& row = it.value();
    const int dir = row.lastBid > 0.0 ? (q.bid > row.lastBid ? 1 : q.bid < row.lastBid ? -1 : 0) : 0;
    row.lastBid = q.bid;
    const QColor col(dir > 0 ? c.up : dir < 0 ? c.down : c.text);
    auto set = [&](int column, const QString& text, bool coloured) {
        QTableWidgetItem* item = m_table->item(r, column);
        if (!item) return;
        item->setText(text);
        if (coloured && dir != 0) item->setForeground(col);
    };
    set(1, price(q.bid, row.digits), true);
    set(2, price(q.ask, row.digits), true);
    set(3, points(q.bid, q.ask, row.digits), false);
    if (q.dayHigh > 0.0) set(4, price(q.dayHigh, row.digits), false);
    if (q.dayLow > 0.0)  set(5, price(q.dayLow, row.digits), false);
    set(6, clockOf(q.timestamp), false);
}

void PopupPricesWindow::openMenu(const QPoint& pos) {
    const auto& c = Theme::p();
    QMenu menu(this);
    menu.setStyleSheet(QString(
        "QMenu{background:%1; border:1px solid %2; padding:3px;}"
        "QMenu::item{padding:5px 22px 5px 12px; color:%3;}"
        "QMenu::item:selected{background:%4; color:%5;}"
        "QMenu::separator{height:1px; background:%2; margin:3px 0;}")
        .arg(c.menuBg, c.menuBorder, c.text, c.menuSel, c.textStrong));
    const int r = m_table->rowAt(pos.y());
    const QString sym = (r >= 0 && m_table->item(r, 0)) ? m_table->item(r, 0)->text() : QString();
    if (!sym.isEmpty()) {
        connect(menu.addAction(tr("Remove %1").arg(sym)), &QAction::triggered,
                this, [this, sym]() { removeSymbol(sym); });
        menu.addSeparator();
    }
    QAction* top = menu.addAction(tr("Always on Top"));
    top->setCheckable(true);
    top->setChecked(m_onTop);
    connect(top, &QAction::triggered, this, [this](bool on) { setOnTop(on); });
    connect(menu.addAction(tr("Close")), &QAction::triggered, this, &QWidget::close);
    menu.exec(m_table->viewport()->mapToGlobal(pos));
}
