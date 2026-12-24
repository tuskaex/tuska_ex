#pragma once
#include <QWidget>
#include <QVector>
#include <QHash>
#include <QDateTime>
#include "core/Models.h"

class QLabel;
class QTableWidget;

// The tools MetaTrader's Market Watch right-click menu opens in a window of
// their own: Tick Chart, Depth Of Market and Popup Prices. Each is fed by the
// same price stream as Market Watch (MainWindow connects
// PriceStream::tickReceived to updateQuote), so none of them polls.

// Tick Chart: every tick of one instrument as a Bid line and an Ask line, one
// step per tick rather than per unit of time, the way MT4 draws it.
class TickChartWindow : public QWidget {
    Q_OBJECT
public:
    TickChartWindow(const QString& symbol, int digits, QWidget* parent = nullptr);
    QString symbol() const { return m_symbol; }

public slots:
    void updateQuote(const Quote& q);

protected:
    void paintEvent(QPaintEvent* e) override;

private:
    struct Tick { double bid; double ask; QDateTime time; };
    QString        m_symbol;
    int            m_digits;
    QVector<Tick>  m_ticks;
    static constexpr int kMaxTicks = 2000;
};

// Depth Of Market. The platform receives the liquidity provider's best bid and
// best ask (level 1) and no deeper levels, so that is what this shows, and it
// says so, rather than inventing a ladder of prices and volumes.
class DepthOfMarketWindow : public QWidget {
    Q_OBJECT
public:
    DepthOfMarketWindow(const QString& symbol, int digits, QWidget* parent = nullptr);
    QString symbol() const { return m_symbol; }

public slots:
    void updateQuote(const Quote& q);

signals:
    // Trading goes through the normal order window, with its confirmation,
    // never straight from this panel.
    void newOrderRequested(const QString& symbol);

private:
    void applyTheme();

    QString m_symbol;
    int     m_digits;
    double  m_lastBid = 0.0;
    QLabel* m_askPrice;
    QLabel* m_bidPrice;
    QLabel* m_spread;
    QLabel* m_time;
    QLabel* m_askCaption;
    QLabel* m_bidCaption;
    QLabel* m_note;
};

// Popup Prices: a small window of large Bid / Ask prices that stays on top of
// other windows. F10 (or the menu) on another symbol adds it to the window.
class PopupPricesWindow : public QWidget {
    Q_OBJECT
public:
    explicit PopupPricesWindow(QWidget* parent = nullptr);
    void addSymbol(const QString& symbol, int digits, const Quote& last);
    bool isEmpty() const { return m_rows.isEmpty(); }

public slots:
    void updateQuote(const Quote& q);

private:
    struct Row { int digits = 5; double lastBid = 0.0; };
    void openMenu(const QPoint& pos);
    void removeSymbol(const QString& symbol);
    void setOnTop(bool on);
    void applyTheme();
    int  rowOf(const QString& symbol) const;

    QTableWidget*       m_table;
    QHash<QString, Row> m_rows;
    bool                m_onTop = true;
};
