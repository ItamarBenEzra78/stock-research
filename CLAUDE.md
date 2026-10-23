# stock-research: מערכת מקומית למחקר מניות

## מה זה
מערכת מקומית למחקר שוק המניות: מורידה נתונים מ-Yahoo Finance (yfinance, בלי מפתח API), שומרת אותם ב-DuckDB, ומאפשרת שאילתות SQL.
הנתונים: מחירי OHLCV יומיים (כל ההיסטוריה), נתונים פונדמנטליים, דיבידנדים ופיצולים.
טכנולוגיות: Python 3.11+, yfinance, DuckDB, pandas.

## תלויות
אין

## איפה הדברים
| נתיב | מה זה |
|---|---|
| `README.md` | התקנה, שימוש, דוגמאות שאילתות וסכמה |
| `config.py` | נתיב מסד הנתונים (`DB_PATH`) ורשימת הטיקרים (`TICKERS`) |
| `fetch.py` | הורדה מלאה ויצירת הטבלאות. `python fetch.py` לכל הטיקרים, או `python fetch.py AAPL MSFT` לחלק |
| `update.py` | עדכון יומי: רק מחירים חדשים מאז התאריך האחרון, ורענון פונדמנטליים |
| `query.py` | מעטפת SQL אינטראקטיבית, עם קיצורים `.tables`, `.schema`, `.count`, `.quit` |
| `requirements.txt` | תלויות Python |
| `stocks.db` (נוצר בהרצה) | מסד הנתונים של DuckDB, לא נכנס ל-git |
| `STATUS.md` | המצב עכשיו והצעד הבא |

הטבלאות: `tickers`, `prices`, `fundamentals`, `dividends`, `splits`.

## תחילת סשן
1. לקרוא את `STATUS.md`.
2. כשמריצים או משנים את המערכת: לקרוא גם את `README.md`.

## סוף סשן
1. לעדכן את `STATUS.md`.
2. commit ו-push.

## כללים של הפרויקט
אין כללים מיוחדים מעבר לבסיס.
