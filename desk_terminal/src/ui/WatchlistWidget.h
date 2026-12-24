#pragma once
#include <QWidget>
#include <QHash>
#include "core/Models.h"

class QLineEdit;
class QPushButton;
class QLabel;
class QTableWidget;
class QTimer;
class QMenu;

// MetaTrader-style Market Watch: a dense table of
// Symbol | Bid | Ask | Spread | High | Low | Time, with a live clock in its
// header, one row per instrument. The arrow in the
// symbol column and the bid/ask colours follow the last tick's direction, which
// is how MT5 signals movement without a separate change column.
//
// Search + market-group filter sit above the table; both hide rows rather than
// rebuilding it, so scroll position and selection survive filtering.
class WatchlistWidget : public QWidget {
    Q_OBJECT
public:
    explicit WatchlistWidget(QWidget* parent = nullptr);

    void setSymbols(const QVector<SymbolSpec>& symbols);
    // Columns the trader has switched off, by key: "spread", "high", "low",
    // "time". Empty means all of them are present — the panel opens narrow and
    // the rest are scrolled to. Symbol, Bid and Ask can never be hidden; they
    // are what the panel is for.
    void setHiddenColumns(const QStringList& keys);
    QStringList hiddenColumns() const { return m_hidden; }

    // Exactly the width the columns currently on show need, chrome included.
    // The host sizes the splitter from this, so turning a column on or off
    // moves the boundary with the chart instead of leaving the new column half
    // cut off at the panel edge — which is what a fixed width did.
    int preferredWidth() const;

    // Starred instruments. The list is the trader's, so the panel takes it in
    // and hands changes back rather than owning where it is stored.
    void setFavourites(const QStringList& symbols);
    QStringList favourites() const { return m_favourites; }

    // Instruments the trader has hidden from the list — MT5's Hide, Hide All
    // and Show All. Kept out of the panel's own storage for the same reason
    // favourites are: it is a preference, and the window owns the Config.
    void setHiddenSymbols(const QStringList& symbols);
    QStringList hiddenSymbols() const { return m_hiddenSymbols; }
    void setGridVisible(bool on);
    bool gridVisible() const { return m_grid; }
    // MT4's "Auto Arrange": while on, the columns are sized to their contents
    // whenever the column set changes. Off leaves the trader's own widths.
    void setAutoArrange(bool on);
    bool autoArrange() const { return m_autoArrange; }
    // MT4's "Sets": named lists of the symbols Market Watch shows, stored as
    // "name=SYM1,SYM2,…". The window owns the Config, so they are handed in
    // and changes handed back, like favourites.
    void setSets(const QStringList& sets);
    QStringList sets() const { return m_sets; }

    // Row colours, as "SYMBOL=name" entries. Colours are stored by NAME rather
    // than as a hex value so the same tag can be tinted differently for the
    // light and dark themes without rewriting what the trader saved.
    void setSymbolColours(const QStringList& pairs);
    QStringList symbolColours() const;
    // The day's high/low from the server, seeding the High and Low columns.
    // Ticks widen them from there, so a seed that never arrives costs the
    // session's own range rather than an empty column.
    // `open` drives the Change column; high/low drive High and Low.
    void setDailyRange(const QString& symbol, double high, double low, double open = 0.0,
                       const QDateTime& day = QDateTime());
    QString currentSymbol() const { return m_selected; }
    void selectSymbol(const QString& symbol);

public slots:
    void updateQuote(const Quote& q);
    void applyTheme();

signals:
    void symbolActivated(const QString& symbol);
    // Double-click is the MT5 gesture for "trade this one" — it opens the
    // order window. Kept separate from symbolActivated, which also fires on a
    // plain selection change and must not pop a dialog on every arrow key.
    void symbolDoubleClicked(const QString& symbol);
    // Right-click -> "Specification", MT5's gesture for reading an
    // instrument's contract terms.
    void specificationRequested(const QString& symbol);
    // The hidden column set changed, so it can be persisted. The panel does
    // not own the Config and must not write it.
    void columnsChanged(const QStringList& hiddenKeys);
    // A symbol was starred or unstarred, so the set can be persisted.
    void favouritesChanged(const QStringList& symbols);
    // The hidden set changed, so it can be persisted.
    void hiddenSymbolsChanged(const QStringList& symbols);
    // Grid lines were switched on or off.
    void gridChanged(bool on);
    // A row colour was set or cleared.
    void symbolColoursChanged(const QStringList& pairs);
    // The rest of MT4's row menu: Tick Chart (Space), Depth Of Market (Alt+B),
    // Popup Prices (F10) and Symbols (Ctrl+U). The windows are the host's.
    void tickChartRequested(const QString& symbol);
    void depthRequested(const QString& symbol);
    void popupPricesRequested(const QString& symbol);
    void symbolsRequested();
    void autoArrangeChanged(bool on);
    void setsChanged(const QStringList& sets);

private:
    struct Row {
        int     row      = -1;
        int     digits   = 5;
        double  lastBid  = 0.0;
        int     dir      = 0;     // last tick direction: -1 down, 0 flat, +1 up
        bool    hasPrice = false; // a quote has arrived; until then the row hides
        // Day's range. Seeded from the server's daily bar where there is one,
        // then widened by every tick — which is also the only source for an
        // instrument the backend has no history for yet.
        double  high     = 0.0;
        double  low      = 0.0;
        bool    hasRange = false;
        QDateTime rangeDay;       // trading day the range belongs to
        // The day's OPEN, which the Change column is measured from. Unlike the
        // range it cannot be reconstructed from ticks — a terminal opened at
        // midday never saw the open — so it stays unset, and Change reads "—",
        // until the daily bar arrives.
        double  dayOpen  = 0.0;
        bool    hasOpen  = false;
        // The server sends the day's open / high / low (at BID) with each
        // tick. Once it has, those values are used as they come — the bar
        // seed and the terminal's own tick tracking no longer touch the row.
        bool    serverDay = false;
        QString group;
    };

    void openMarketMenu();
    // Right-click menu on a row. Acts on the row under the cursor, which it
    // selects first — acting on the previous selection instead is how a trader
    // ends up reading the wrong instrument's terms.
    void openRowMenu(const QPoint& pos);
    // Symbol in table row `row`, or empty if the row is not one. Rows map
    // straight into m_all, which applyFilter() only ever hides rows in.
    QString symbolAt(int row) const;
    void applyColumns();          // applies the hidden set to the table
    // "★ ▲  EURUSD" — the direction arrow, with a star in front when the
    // instrument is a favourite. One place builds it so the initial fill and
    // every tick agree.
    QString symbolLabel(const QString& symbol, const char* arrow) const;
    void toggleFavourite(const QString& symbol);
    void hideSymbol(const QString& symbol);
    void hideAllSymbols();
    void showAllSymbols();
    // Sizes every column to the widest thing in it — MT5's "Auto Arrange".
    void autoArrangeColumns();
    // Sets: show exactly a saved set's symbols, save the current list as a
    // set, remove one.
    void applySet(const QString& name);
    void saveSetAs();
    void removeSet(const QString& name);
    // The Sets ▸ submenu, filled into `menu`.
    void fillSetsMenu(QMenu* menu);
    void setSymbolColour(const QString& symbol, const QString& colourName);
    // Paints one row from its colour tag, or clears it back to the table's own
    // alternating background.
    void paintRowColour(const QString& symbol);
    // The tag's tint for the ACTIVE theme. An empty name means no tag.
    static QColor tintFor(const QString& colourName);
    // Column index for an optional column's key, or -1.
    static int columnForKey(const QString& key);
    // Redraws one row's Change cell from its day open and last bid.
    void refreshChange(const Row& row);
    void applyFilter();
    void setMarket(const QString& group);
    void onSelectionChanged();
    static QString marketGroup(const QString& category);

    QLineEdit*    m_search;
    QPushButton*  m_marketBtn;
    QLabel*       m_title;
    QTableWidget* m_table;
    QTimer*       m_clock;

    QVector<SymbolSpec>  m_all;
    QString              m_activeGroup;   // "" = all
    QString              m_selected;
    QStringList          m_hidden;        // columns switched off by the trader
    QStringList          m_favourites;    // starred instruments
    bool                 m_favOnly = false;   // the filter is showing only those
    QStringList          m_hiddenSymbols;     // instruments switched off
    bool                 m_grid = true;
    bool                 m_autoArrange = true;
    QStringList          m_sets;              // "name=SYM1,SYM2,…"
    QHash<QString, QString> m_colours;   // symbol -> colour name
    QHash<QString, Row>  m_rows;
    bool                 m_selecting = false;   // guards programmatic selection
};
