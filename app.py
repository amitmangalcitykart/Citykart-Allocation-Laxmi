import streamlit as st
import pandas as pd
import oracledb
from sqlalchemy import create_engine, text, types
import os

# ─────────────────────────────
# STREAMLIT CONFIG
# ─────────────────────────────
st.set_page_config(layout="wide")


col1, col2 = st.columns([7,2])

with col1:
    st.markdown("""
        <h1>📊 Citykart Enterprise DB Tool</h1>
        <p style='color:gray;'>Upload → Compare → Backup → Append / Overwrite / Merge</p>
    """, unsafe_allow_html=True)

with col2:
    logo_path = os.path.join(os.path.dirname(__file__), "logo.png")
    if os.path.exists(logo_path):
        st.image(logo_path, width=120)




# ─────────────────────────────
# ORACLE THICK MODE INIT
# ─────────────────────────────
oracledb.init_oracle_client(
    lib_dir=r"C:\oracle\instantclient_19_24\instantclient_23_0"
)

# ─────────────────────────────
# DATABASE CONNECTION
# ─────────────────────────────
DB_URL = "oracle+oracledb://Report:Report@10.0.0.15:1521/?service_name=Ginesys"

@st.cache_resource
def get_engine():
    return create_engine(DB_URL, pool_size=10, max_overflow=20)

engine = get_engine()

# Test connection
try:
    with engine.connect():
        st.success("✅ Oracle Connected Successfully")
except Exception as e:
    st.error(f"❌ Connection Error: {e}")


# ─────────────────────────────
# 🔐 LOGIN UI
# ─────────────────────────────
st.sidebar.title("🔐 Login")

users = {
    "amit": {"password": "amit123", "role": "Admin"},
    "laxmi": {"password": "laxmi123", "role": "Admin"},
    "operator1": {"password": "op123", "role": "Operator"},
    "operator2": {"password": "op123", "role": "Operator"},
    "viewer1": {"password": "view123", "role": "Viewer"},
    "viewer2": {"password": "view123", "role": "Viewer"},
}

username = st.sidebar.text_input("Username")
password = st.sidebar.text_input("Password", type="password")

if username in users and password == users[username]["password"]:
    role = users[username]["role"]
    st.sidebar.success(f"Logged in as {role}")
else:
    st.sidebar.warning("Enter valid credentials")
    st.stop()

# ─────────────────────────────
# ROLE PERMISSIONS
# ─────────────────────────────
can_overwrite = role == "Admin"
can_append = role in ["Operator", "Admin"]
can_merge = role in ["Operator", "Admin"]

# ─────────────────────────────
# AUDIT LOG FUNCTION
# ─────────────────────────────
def log_action(action_name):
    try:
        with engine.begin() as conn:

            conn.execute(text("""
                BEGIN
                    EXECUTE IMMEDIATE '
                    CREATE TABLE REPORT.T_TOOL_AUDIT_LOG (
                        USERNAME VARCHAR2(100),
                        ROLE VARCHAR2(50),
                        ACTION VARCHAR2(200),
                        ACTION_TIME DATE
                    )';
                EXCEPTION
                    WHEN OTHERS THEN
                        IF SQLCODE != -955 THEN RAISE; END IF;
                END;
            """))

            conn.execute(text("""
                INSERT INTO REPORT.T_TOOL_AUDIT_LOG
                (USERNAME, ROLE, ACTION, ACTION_TIME)
                VALUES (:user, :role, :action, SYSDATE)
            """), {"user": username, "role": role, "action": action_name})

    except:
        pass


# ─────────────────────────────
# 🔹 FETCH TABLE DATATYPES
# ─────────────────────────────
def get_oracle_table_dtypes(schema, table):

    query = """
        SELECT COLUMN_NAME, DATA_TYPE, DATA_LENGTH, DATA_PRECISION, DATA_SCALE
        FROM ALL_TAB_COLUMNS
        WHERE OWNER = :schema
        AND TABLE_NAME = :table
    """

    with engine.connect() as conn:
        df = pd.read_sql(
            text(query),
            conn,
            params={"schema": schema.upper(), "table": table.upper()}
        )
    
     # 🔹 Normalize column names (IMPORTANT)
    df.columns = df.columns.str.upper().str.strip()

    dtype_map = {}

    for _, row in df.iterrows():

        col = row["COLUMN_NAME"]
        dtype = row["DATA_TYPE"]

        if dtype == "NUMBER":
            dtype_map[col] = types.Numeric()

        elif dtype == "VARCHAR2":
            dtype_map[col] = types.VARCHAR(row["DATA_LENGTH"])

        elif dtype == "CHAR":
            dtype_map[col] = types.CHAR(row["DATA_LENGTH"])

        elif dtype == "DATE":
            dtype_map[col] = types.Date()

        elif dtype == "TIMESTAMP":
            dtype_map[col] = types.DateTime()

        else:
            dtype_map[col] = types.VARCHAR(255)

    return dtype_map

# ─────────────────────────────
# CONVERT CSV DATA TO ORACLE DATATYPES
# ─────────────────────────────
def convert_dataframe_types(df, dtype_mapping):

    for col, dtype in dtype_mapping.items():

        if col not in df.columns:
            continue

        try:
            if isinstance(dtype, types.Numeric):
                df[col] = pd.to_numeric(df[col], errors="coerce")

            elif isinstance(dtype, types.Date):
                df[col] = pd.to_datetime(df[col], errors="coerce").dt.date

            elif isinstance(dtype, types.DateTime):
                df[col] = pd.to_datetime(df[col], errors="coerce")

            else:
                df[col] = df[col].astype(str)

        except:
            pass

    return df

# ─────────────────────────────
# FILE UPLOAD
# ─────────────────────────────
uploaded_file = st.file_uploader(
    "Upload Data File",
    type=["csv","xlsx","xlsm","xls","xlsb"]
)

TABLE_SCHEMA = st.text_input("Schema Name", "MISRETAIL").upper()
TABLE_NAME = st.text_input("Table Name", "T_USER_INPUT_TEMP_TABLE").upper()

if uploaded_file:

    file_name = uploaded_file.name.lower()

    # ───────── FILE READ ─────────
    try:
        if file_name.endswith(".csv"):
            csv_df = pd.read_csv(uploaded_file, sep=None, engine="python")

        elif file_name.endswith((".xlsx", ".xls", ".xlsm")):
            csv_df = pd.read_excel(uploaded_file)

        elif file_name.endswith(".xlsb"):
            csv_df = pd.read_excel(uploaded_file, engine="pyxlsb")

        else:
            st.error("Unsupported file format")
            st.stop()

    except Exception as e:
        st.error(f"File read error: {e}")
        st.stop()

    csv_df.columns = (
        csv_df.columns
        .str.upper()
        .str.strip()
        .str.replace('\n','', regex=False)
        .str.replace('\t','', regex=False)
    )

    # ───────── DATABASE READ ─────────
    try:
        with engine.connect() as conn:
            db_df = pd.read_sql(
                text(f"SELECT * FROM {TABLE_SCHEMA}.{TABLE_NAME}"),
                conn
            )

        db_df.columns = (
            db_df.columns
            .str.upper()
            .str.strip()
            .str.replace('\n','', regex=False)
            .str.replace('\t','', regex=False)
        )

    except Exception as e:
        st.error(f"Database read error: {e}")
        st.stop()

    csv_df.columns = (
        csv_df.columns
        .str.upper()
        .str.strip()
        .str.replace('\n','', regex=False)
        .str.replace('\t','', regex=False)
    )

    if set(csv_df.columns) != set(db_df.columns):

        st.error("❌ Column mismatch detected.")

        csv_cols = set(csv_df.columns)
        db_cols = set(db_df.columns)

        st.write("### Columns in File but NOT in DB")
        st.write(list(csv_cols - db_cols))

        st.write("### Columns in DB but NOT in File")
        st.write(list(db_cols - csv_cols))

        st.stop()

    csv_df = csv_df[db_df.columns]

    # Dynamic dtype mapping
    dtype_mapping = get_oracle_table_dtypes(TABLE_SCHEMA, TABLE_NAME)

    csv_df = convert_dataframe_types(csv_df, dtype_mapping)

    # ─────────────────────────────
    # DUPLICATE HANDLING
    # ─────────────────────────────
    duplicate_mask = csv_df.duplicated(keep=False)
    duplicate_data = csv_df[duplicate_mask]
    unique_csv = csv_df.drop_duplicates()

    # ─────────────────────────────
    # FULL ROW COMPARISON
    # ─────────────────────────────
    db_compare = db_df.fillna("##NULL##").astype(str)
    csv_compare = unique_csv.fillna("##NULL##").astype(str)

    db_rows = set(tuple(x) for x in db_compare.values)
    csv_rows = set(tuple(x) for x in csv_compare.values)

    new_rows = pd.DataFrame(list(csv_rows - db_rows), columns=db_df.columns)
    db_only_rows = pd.DataFrame(list(db_rows - csv_rows), columns=db_df.columns)
    matching_rows = len(csv_rows & db_rows)

    # ─────────────────────────────
    # METRICS
    # ─────────────────────────────
    st.subheader("📊 Data Comparison Summary")

    c1, c2, c3, c4, c5, c6, c7 = st.columns(7)
    c1.metric("DB Total Rows", len(db_df))
    c2.metric("Uploaded Rows", len(csv_df))
    c3.metric("Unique Rows (File)", len(unique_csv))
    c4.metric("Matching Rows", matching_rows)
    c5.metric("New Rows", len(new_rows))
    c6.metric("DB Only Rows", len(db_only_rows))
    c7.metric("Duplicate Rows", len(duplicate_data))

    if len(new_rows) > 0:
        st.markdown("## 🆕 New Unique Rows")
        st.dataframe(new_rows)

    if len(db_only_rows) > 0:
        st.markdown("## 📉 DB Only Rows")
        st.dataframe(db_only_rows)

    if len(duplicate_data) > 0:
        st.markdown("## ⚠ Duplicate Rows")
        st.dataframe(duplicate_data)

    # ─────────────────────────────
    # BACKUP & OVERWRITE
    # ─────────────────────────────
    if can_overwrite:
        if st.button("🚀 Backup & Overwrite Table"):

            TEMP_TABLE = f"{TABLE_NAME}_TEMP"

            try:
                with engine.begin() as conn:

                    try:
                        conn.execute(text(f"DROP TABLE {TABLE_SCHEMA}.{TEMP_TABLE}"))
                    except:
                        pass

                    conn.execute(text(f"""
                        CREATE TABLE {TABLE_SCHEMA}.{TEMP_TABLE}
                        AS SELECT * FROM {TABLE_SCHEMA}.{TABLE_NAME}
                    """))

                    conn.execute(text(f"DROP TABLE {TABLE_SCHEMA}.{TABLE_NAME}"))

                unique_csv.to_sql(
                    TABLE_NAME,
                    engine,
                    schema=TABLE_SCHEMA,
                    if_exists="replace",
                    index=False,
                    chunksize=5000,
                    dtype=dtype_mapping
                )

                log_action("Backup & Overwrite")

                st.success("🎉 Backup Created & Overwritten Successfully!")

            except Exception as e:
                st.error(f"Operation Failed: {e}")

    # ─────────────────────────────
    # APPEND
    # ─────────────────────────────
    if can_append:
        if st.button("➕ Append New Unique Rows Only"):

            if len(new_rows) == 0:
                st.warning("No new rows to append.")
            else:

                new_rows.to_sql(
                    TABLE_NAME,
                    engine,
                    schema=TABLE_SCHEMA,
                    if_exists="append",
                    index=False,
                    chunksize=5000,
                    dtype=dtype_mapping
                )

                log_action("Append New Rows")

                st.success("Rows appended successfully!")


        # ─────────────────────────────
    # 🛡 BACKUP & APPEND NEW UNIQUE ROWS
    # ─────────────────────────────
    if can_append:
        if st.button("🛡 Backup & Append New Unique Rows"):

            if len(new_rows) == 0:
                st.warning("No new rows to append.")
            else:

                TEMP_TABLE = f"{TABLE_NAME}_TEMP"

                try:
                    with engine.begin() as conn:

                        # Drop temp if exists
                        try:
                            conn.execute(text(f"DROP TABLE {TABLE_SCHEMA}.{TEMP_TABLE}"))
                        except:
                            pass

                        # Create backup table
                        conn.execute(text(f"""
                            CREATE TABLE {TABLE_SCHEMA}.{TEMP_TABLE}
                            AS SELECT * FROM {TABLE_SCHEMA}.{TABLE_NAME}
                        """))

                    # Append new rows
                    new_rows.to_sql(
                        TABLE_NAME,
                        engine,
                        schema=TABLE_SCHEMA,
                        if_exists="append",
                        index=False,
                        chunksize=5000,
                        dtype=dtype_mapping
                    )

                    log_action("Backup & Append New Rows")

                    st.success(f"🎉 Backup Created & {len(new_rows)} rows appended successfully!")

                except Exception as e:
                    st.error(f"Operation Failed: {e}")

# ─────────────────────────────
# ROLE ACTIVITY HISTORY
# ─────────────────────────────
st.markdown("## 📜 Role Activity History")

try:
    with engine.connect() as conn:
        audit_df = pd.read_sql(
            text("SELECT * FROM REPORT.T_TOOL_AUDIT_LOG ORDER BY ACTION_TIME DESC"),
            conn
        )
    

    st.dataframe(audit_df, use_container_width=True)

except:
    st.info("No activity history yet.")