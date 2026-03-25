import streamlit as st
import pandas as pd
from sqlalchemy import create_engine, text
import os
from datetime import datetime
import oracledb

# ─────────────────────────────
# PAGE CONFIG
# ─────────────────────────────
st.set_page_config(
    page_title="Citykart Enterprise DB Tool",
    layout="wide"
)

# ─────────────────────────────
# DATABASE CONNECTION
# ─────────────────────────────
DB_URL = "oracle+oracledb://Report:Report@10.0.0.15:1521/?service_name=Ginesys"

@st.cache_resource
def get_engine():
    return create_engine(DB_URL)

engine = get_engine()

# ─────────────────────────────
# 🔐 LOGIN UI
# ─────────────────────────────
st.sidebar.title("🔐 Login")

users = {
    # Admins
    "amit": {"password": "amit123", "role": "Admin"},
    "laxmi": {"password": "laxmi123", "role": "Admin"},

    # Operators
    "operator1": {"password": "op123", "role": "Operator"},
    "operator2": {"password": "op123", "role": "Operator"},

    # Viewers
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
# HEADER WITH RIGHT LOGO
# ─────────────────────────────

col1, col2 = st.columns([6,1])

with col1:
    st.markdown(
        """
        <h1 style='margin-bottom:0;'>📊 Citykart Enterprise DB Tool</h1>
        <p style='color:gray; margin-top:0;'>
        Upload → Compare → Backup → Append / Overwrite / Merge
        </p>
        """,
        unsafe_allow_html=True
    )

with col2:
    base_dir = os.path.dirname(__file__)
    logo_path = os.path.join(base_dir, "logo.png")
    st.image(logo_path, width=200)

# ─────────────────────────────
# FILE UPLOAD
# ─────────────────────────────
uploaded_file = st.file_uploader("Upload CSV File", type=["csv"])

TABLE_SCHEMA = st.text_input("Schema Name", "MISRETAIL").upper()
TABLE_NAME = st.text_input("Table Name", "T_USER_INPUT_TEMP_TABLE").upper()

if uploaded_file:

    csv_df = pd.read_csv(uploaded_file)
    csv_df.columns = csv_df.columns.str.upper()

    try:
        with engine.connect() as conn:
            db_df = pd.read_sql(
                text(f"SELECT * FROM {TABLE_SCHEMA}.{TABLE_NAME}"),
                conn
            )
    except Exception as e:
        st.error(f"Connection Error: {e}")
        st.stop()

    db_df.columns = db_df.columns.str.upper()

    if set(csv_df.columns) != set(db_df.columns):
        st.error("❌ Column mismatch detected.")
        st.stop()

    csv_df = csv_df[db_df.columns]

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

    # DISPLAY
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
                    index=False
                )

                log_action("Backup & Overwrite")

                st.success("🎉 Backup Created & Overwritten Successfully!")

            except Exception as e:
                st.error(f"Operation Failed: {e}")
    else:
        st.info("Overwrite disabled for your role")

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
                    index=False
                )

                log_action("Append New Rows")

                st.success("Rows appended successfully!")
    else:
        st.info("Append disabled for your role")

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

                        # Create backup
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
                        index=False
                    )

                    log_action("Backup & Append New Rows")

                    st.success(f"🎉 Backup Created & {len(new_rows)} rows appended successfully!")

                except Exception as e:
                    st.error(f"Operation Failed: {e}")
    else:
        st.info("Backup & Append disabled for your role")

    # ─────────────────────────────
    # 🔑 SMART MERGE (RESTORED)
    # ─────────────────────────────
    if can_merge:

        st.markdown("### 🔑 Select Primary Key Column(s)")

        primary_key_columns = st.multiselect(
            "Select One or More Columns to Form Primary Key",
            db_df.columns
        )

        if primary_key_columns:

            composite_key_expression = " || '_' || ".join(
                [f"t.{col}" for col in primary_key_columns]
            )

            source_key_expression = " || '_' || ".join(
                [f"s.{col}" for col in primary_key_columns]
            )

            sample_row = unique_csv.iloc[0]
            sample_key = "_".join(
                [str(sample_row[col]) for col in primary_key_columns]
            )

            st.markdown("#### 🔎 Sample Composite Key Preview")
            st.code(sample_key)

            selected_columns = st.multiselect(
                "Select Columns to Update (leave blank = full row update)",
                db_df.columns
            )

            if st.button("🔄 Smart MERGE (Insert + Update)"):

                try:
                    with engine.begin() as conn:

                        for _, row in unique_csv.iterrows():

                            update_cols = selected_columns if selected_columns else db_df.columns

                            set_clause = ", ".join(
                                [f"{col} = :{col}" for col in update_cols]
                            )

                            merge_sql = f"""
                            MERGE INTO {TABLE_SCHEMA}.{TABLE_NAME} t
                            USING (
                                SELECT {",".join([f":{col} AS {col}" for col in db_df.columns])}
                                FROM dual
                            ) s
                            ON ({composite_key_expression} = {source_key_expression})
                            WHEN MATCHED THEN
                                UPDATE SET {set_clause}
                            WHEN NOT MATCHED THEN
                                INSERT ({",".join(db_df.columns)})
                                VALUES ({",".join([f"s.{c}" for c in db_df.columns])})
                            """

                            conn.execute(text(merge_sql), **row.to_dict())

                    log_action("Smart MERGE")

                    st.success("🎉 MERGE Completed Successfully!")

                except Exception as e:
                    st.error(f"MERGE Failed: {e}")
    else:
        st.info("MERGE disabled for your role")

# ─────────────────────────────
# 📜 ROLE ACTIVITY HISTORY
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
