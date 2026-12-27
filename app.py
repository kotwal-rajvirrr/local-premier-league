"""Local Premier League | CBSE Class XII Informatics Practices (065).

Keep app.py, players.csv and requirements.txt together. Use Python 3.11+.
Install once with python -m pip install -r requirements.txt
Start the website with streamlit run app.py
"""

import os
import secrets
import time
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from unicodedata import category, normalize
from urllib.parse import urlsplit

import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st
from filelock import FileLock, Timeout

TEAMS = ["Jammu Knights", "Kashmir Sultans", "Chenab Strikers", "Pir Panjal Royals"]
COLOURS = ["blue", "green", "orange", "violet"]
state = st.session_state

# 1. Data handling with pandas. The original CSV has exactly six columns.
CSV_FILE = Path(__file__).resolve().with_name("players.csv")
COLUMNS = ["Player_ID", "Name", "Region", "Role", "Base_Price_Lakhs", "Rating"]
ROLES = ["Batter", "Bowler", "All-Rounder", "Wicketkeeper"]


class RosterError(ValueError):
    """An error that can be explained directly to the person using the form."""


def plain_text(value, field, limit):
    # Allow names in Indian scripts, initials, apostrophes and names like
    # Sunil Kumar (Pacer). A formula or a Markdown link cannot start a cell.
    text = normalize("NFC", str(value)).strip(" ")
    if not text or len(text) > limit or not text[0].isalpha():
        raise RosterError(f"{field} must start with a letter and have 1–{limit} characters.")
    for char in text:
        if not (char.isalnum() or category(char).startswith("M") or char in " .-'’()&"):
            raise RosterError(f"Check {field}. Use letters, digits, spaces and ordinary name punctuation.")
    return text


def validate(df):
    """Use the same checks for the original CSV and for every proposed change."""
    if list(df.columns) != COLUMNS:
        raise RosterError("Check the six column headings and the number of fields in each row.")
    if df.isna().any().any():
        raise RosterError("Fill in all six fields for every player.")
    df = df.copy()
    ids = df["Player_ID"].astype(str).str.strip(" ")
    if not ids.str.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,15}").all():
        raise RosterError("Use a 1–16 character ID. Start with a letter or digit and use only A–Z, 0–9, - or _.")
    if not ids.str.upper().is_unique:
        raise RosterError("That player ID is already in use. Each ID must be unique.")
    df["Player_ID"] = ids.str.upper()
    for field, limit in [("Name", 80), ("Region", 60)]:
        labels = [plain_text(value, field, limit) for value in df[field]]
        df[field] = pd.Series(labels, index=df.index, dtype=str)
    if not df["Role"].isin(ROLES).all():
        raise RosterError("Select one of the four player roles.")
    for column, label, low in [("Base_Price_Lakhs", "Base price", 20), ("Rating", "Rating", 0)]:
        values = df[column].astype(str).str.strip(" ")
        if not values.str.fullmatch(r"[0-9]{1,3}").all() or not values.astype(int).between(low, 100).all():
            raise RosterError(f"{label} must be a whole number from {low} to 100.")
        df[column] = values.astype(int)
    return df


def read_players(data):
    # Read the exact bytes we will compare at save time. Preserve IDs like 001.
    try:
        df = pd.read_csv(BytesIO(data), encoding="utf-8-sig", dtype=str,
                         keep_default_na=False, engine="python", skip_blank_lines=False)
    except (ValueError, pd.errors.ParserError):
        raise RosterError("Cannot read players.csv. Check its headings and CSV format.") from None
    # Unexpected extra fields can make pandas treat the first column as an index.
    if not isinstance(df.index, pd.RangeIndex):
        raise RosterError("Each row in players.csv must contain exactly six fields.")
    return validate(df)


def change_player(df, action, old_id, fields):
    """Add, edit or delete one row of a copy. A rejected change leaves df intact."""
    updated = df.copy()
    if action in ["Add", "Edit"]:
        # Check the new values before assigning them to typed DataFrame columns.
        record = validate(pd.DataFrame([fields], columns=COLUMNS))
        fields = record.loc[0].tolist()
    if action == "Add":
        updated.loc[len(updated)] = fields
    else:
        # Boolean indexing finds the original row, even if the ID is being edited.
        rows = updated.index[updated["Player_ID"] == old_id]
        if len(rows) != 1:
            raise RosterError("Select an existing player.")
        row = rows[0]
        if action == "Edit":
            updated.loc[row] = fields
        elif action == "Delete":
            if fields.strip().upper() != old_id:
                raise RosterError("Enter the selected player's ID to confirm deletion.")
            updated = updated.drop(index=row).reset_index(drop=True)
        else:
            raise RosterError("Choose Add, Edit or Delete.")
    return validate(updated)


# 2. Streamlit access and saving. No separate credentials or config file is needed.
def local_server():
    # Streamlit can listen on all interfaces by default. Limit editing to a
    # local browser. The one-time terminal code authenticates the operator.
    if not st.runtime.exists() or st.context.is_embedded:
        return False
    if not st.get_option("server.enableCORS") or not st.get_option("server.enableXsrfProtection"):
        return False
    local = ("localhost", "127.0.0.1", "::1")
    address = st.get_option("server.address")
    if address and address not in local:
        return False
    if st.context.ip_address not in (None, "127.0.0.1", "::1", "::ffff:127.0.0.1"):
        return False
    headers = st.context.headers
    try:
        host = urlsplit("//" + headers.get("Host", "")).hostname
        origin = urlsplit(headers.get("Origin", "")).hostname
    except ValueError:
        return False
    return host in local and origin in local


def storage_folder():
    # Give each project its own lock and backup in the current user's profile.
    # This keeps only the three project files in the app folder.
    location = os.path.normcase(str(CSV_FILE))
    project = sha256(location.encode("utf-8")).hexdigest()[:16]
    return Path.home() / ".local_premier_league" / project


def unlocked():
    return (local_server() and state.get("managing", False) and "players" not in state
            and time.monotonic() < state.get("unlocked_until", 0))


def lock_editor():
    for key in ["managing", "code", "code_end", "tries", "unlocked_until",
                "snapshot", "before_save", "notice", "revision", "operation"]:
        state.pop(key, None)


def issue_code():
    lock_editor()
    state.managing = True
    if local_server():
        state.code = secrets.token_hex(6).upper()
        state.code_end = time.monotonic() + 300
        state.tries = 5
        # This code works only in the tab that requested it. Never show it in the page.
        print(f"Local Premier League | One-time editor code: {state.code} (5 minutes)", flush=True)


def ask_for_code():
    st.button("Back to setup", icon=":material/arrow_back:", on_click=lock_editor)
    st.subheader("Unlock player management")
    if not local_server():
        st.warning("Open Streamlit’s Local URL on the computer running this app to manage players.")
        st.caption("For a local-only server, stop Streamlit and restart it with the command below.")
        st.code("streamlit run app.py --server.address 127.0.0.1", language="bash")
        return
    if "unlocked_until" in state:
        lock_editor()
        state.managing = True
        st.warning("Your editor session expired. Any unsaved change was discarded.")
    if "code" in state and time.monotonic() >= state.code_end:
        state.pop("code")
        st.warning("This code expired. Request a new code.")
    if "code" in state:
        with st.form("unlock", clear_on_submit=True):
            st.write("Copy the one-time code from the terminal where you started Streamlit.")
            st.caption("The code works in this tab for 5 minutes. Access lasts 15 minutes.")
            entered = st.text_input("One-time code", type="password", max_chars=24)
            submitted = st.form_submit_button("Unlock editor", type="primary", icon=":material/lock_open:")
        if submitted:
            if secrets.compare_digest(entered.strip().upper().encode(), state.code.encode()):
                state.pop("code")
                state.unlocked_until = time.monotonic() + 900
                st.rerun()
            state.tries -= 1
            if state.tries == 0:
                state.pop("code")
                st.error("Too many incorrect attempts. Request a new code.")
            else:
                word = "attempt" if state.tries == 1 else "attempts"
                st.error(f"Incorrect code. You have {state.tries} more {word}.")
    st.button("Request new code", on_click=issue_code)


def _replace_file(path, data):
    # Write beside the destination so the final rename is on the same drive.
    temp = NamedTemporaryFile(dir=path.parent, prefix=".roster-", delete=False)
    try:
        with temp:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp.name, path)
    finally:
        if os.path.exists(temp.name):
            os.unlink(temp.name)


def save_change(action, old_id, fields):
    # Verify access on the server for every save, including delayed form submits.
    if not unlocked():
        raise RosterError("Unlock the editor before saving.")
    original = state.snapshot
    df = read_players(original)
    updated = change_player(df, action, old_id, fields)
    if updated.equals(df):
        raise RosterError("No details changed. Edit a field before saving.")
    data = updated.to_csv(index=False, lineterminator="\n").encode("utf-8")

    # Compare and replace under one lock, shared by all tabs and app instances.
    folder = storage_folder()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with FileLock(folder / "players.csv.lock", timeout=3):
        if CSV_FILE.read_bytes() != original:
            raise RosterError("Another change was saved. Reload the roster and review it before trying again.")
        if not unlocked():
            raise RosterError("Editor access expired. Unlock the editor and try again.")
        _replace_file(folder / "players.csv.bak", original)
        _replace_file(CSV_FILE, data)
    state.before_save = original
    state.snapshot = data
    state.revision += 1
    verb = {"Add": "added", "Edit": "updated", "Delete": "deleted"}[action]
    player_id = old_id if action == "Delete" else fields[0].strip().upper()
    unit = "player" if len(updated) == 1 else "players"
    state.notice = f"Player {player_id} {verb}. Saved {len(updated)} {unit} to players.csv."


def player_form(df, action, old_id):
    # Each selection has its own form so a draft cannot carry over to another ID.
    key = f"{state.revision}_{action}_{old_id}"
    if old_id is None:
        values = ["", "", "", ROLES[0], 20, 75]
    else:
        values = df.loc[df["Player_ID"] == old_id].iloc[0].tolist()
    player_id, name, region, role, price, rating = values

    with st.form(key, enter_to_submit=False):
        if action == "Delete":
            st.warning(f"Remove {name} ({player_id}) from the player pool?")
            st.write(f"{region}   ·   {role}   ·   ₹{price} L   ·   Rating {rating}/100")
            fields = st.text_input(f"Type {player_id} to confirm deletion", max_chars=16)
            submitted = st.form_submit_button("Delete player", icon=":material/delete:")
        else:
            left, middle, right = st.columns([1, 2, 1.4])
            player_id = left.text_input("Player ID", player_id, max_chars=16,
                                        placeholder="e.g. LP01", help="Unique, ignoring case.")
            name = middle.text_input("Name", name, max_chars=80, placeholder="Full name")
            region = right.text_input("Region", region, max_chars=60, placeholder="e.g. Jammu")
            left, middle, right = st.columns(3)
            role = left.selectbox("Role", ROLES, index=ROLES.index(role))
            price = middle.number_input("Base price (lakhs)", 20, 100, int(price), step=1)
            rating = right.number_input("Rating out of 100", 0, 100, int(rating), step=1)
            fields = [player_id, name, region, role, price, rating]
            label = "Add player" if action == "Add" else "Save changes"
            submitted = st.form_submit_button(label, type="primary", icon=":material/save:")
    if submitted:
        try:
            save_change(action, old_id, fields)
        except RosterError as error:
            st.error(str(error))
        except Timeout:
            st.error("The roster is busy. Wait a few seconds and try again.")
        except OSError:
            st.error("Could not save. Close the CSV in Excel and check that the project and user folders are writable.")
        else:
            st.rerun()


def manage_players():
    if not unlocked():
        ask_for_code()
        return

    with st.container(horizontal=True, vertical_alignment="center"):
        st.subheader("Manage players", width="stretch")
        reload_roster = st.button("Reload roster", icon=":material/refresh:",
                                  help="Discard drafts and load the latest CSV.")
        st.button("Lock & return", icon=":material/lock:", on_click=lock_editor)
    st.caption("Changes are saved to players.csv for future auctions. Live auctions keep their original players.")
    notice = st.empty()

    # Hold the same view until a save or an explicit reload, even on a rerun.
    if reload_roster:
        state.pop("snapshot", None)
    if "snapshot" not in state:
        try:
            raw = CSV_FILE.read_bytes()
            read_players(raw)
        except RosterError as error:
            st.error(str(error))
            return
        except OSError:
            st.error("Cannot open players.csv. Check the file and its permissions.")
            return
        state.snapshot = raw
        state.revision = state.get("revision", 0) + 1
    df = read_players(state.snapshot)
    if df.empty:
        st.info("The player pool is empty. Add a player to enable auctions.")
        action = "Add"
    else:
        action = st.segmented_control("Action", ["Edit", "Add", "Delete"], required=True,
                                      default="Edit", key="operation", label_visibility="collapsed")
    old_id = None
    if action != "Add":
        names = dict(zip(df["Player_ID"], df["Name"]))
        old_id = st.selectbox(f"Select a player to {action.lower()}", list(names), index=None,
                              format_func=lambda code: f"{code}  ·  {names[code]}",
                              key=f"choose_{state.revision}_{action}", placeholder="Search for a name or ID")
    if action == "Add" or old_id is not None:
        player_form(df, action, old_id)

    st.divider()
    with st.container(horizontal=True, vertical_alignment="center"):
        st.subheader(f"Player pool · {len(df)}", width="stretch")
        if "before_save" in state:
            st.download_button("Download previous roster", state.before_save, file_name="players_previous.csv",
                               mime="text/csv", icon=":material/history:", on_click="ignore",
                               help="The data just before your last save in this session.")
        st.download_button("Download roster", state.snapshot, file_name="players.csv",
                           mime="text/csv", icon=":material/download:", on_click="ignore")
    labels = {"Player_ID": "ID", "Base_Price_Lakhs": "Base (L)"}
    st.dataframe(df.rename(columns=labels), hide_index=True, width="stretch")
    with st.expander("Backup location"):
        st.caption("Each save keeps the previous CSV here. The next save replaces this backup.")
        st.code(str(storage_folder() / "players.csv.bak"), language=None)
    # Confirm a save once the table and both download buttons are up to date.
    if "notice" in state:
        notice.success(state.pop("notice"))


# 3. Auction setup, bidding and analysis. Sales stay in the browser session.
# All bids are in whole lakhs. A blank leader means bidding has not opened.
def clear_bids():
    state.leader = ""
    state.bid = 0


def start_auction(shown_data):
    # Avoid starting with an out-of-date list if another tab just changed it.
    try:
        if CSV_FILE.read_bytes() != shown_data:
            state.start_error = "The roster changed. Review the updated list before starting."
            return
    except OSError:
        state.start_error = "Cannot open players.csv. Check the file permissions."
        return
    roster = read_players(shown_data)
    if roster.empty or state.get("managing", False):
        return
    # Add three columns to a private copy. Pending means still in the queue.
    df = roster.copy()
    df["Status"] = "Pending"
    df["Team"] = ""
    df["Sold_Price_Lakhs"] = 0
    state.players = df
    state.purse = state.start_amount
    state.queue = list(df.index)
    state.last_result = ""
    clear_bids()


def team_summary():
    # Boolean indexing selects bought players. Grouping counts and totals sales.
    df = state.players
    sold = df[df["Status"] == "Sold"]
    totals = sold.groupby("Team")["Sold_Price_Lakhs"].agg(["count", "sum"])
    totals.columns = ["Players", "Spent (L)"]
    # Keep all four franchises, even when they have bought nobody.
    totals = totals.reindex(TEAMS, fill_value=0)
    totals["Start (L)"] = state.purse
    # Derive the balance from sales so a page rerun never charges a team twice.
    totals["Remaining (L)"] = totals["Start (L)"] - totals["Spent (L)"]
    return totals[["Players", "Start (L)", "Spent (L)", "Remaining (L)"]]


def place_bid(row, team, increase):
    # Recheck the active row and the purse even if a button was clicked twice.
    if not state.queue or row != state.queue[0] or team == state.leader:
        return
    if increase not in [0, 10, 25] or (increase == 0 and state.leader):
        return
    base = int(state.players.loc[row, "Base_Price_Lakhs"])
    offer = max(base, state.bid) + increase
    if offer <= team_summary().loc[team, "Remaining (L)"]:
        state.bid = offer
        state.leader = team


def decide(row, result):
    # Only the front player can be decided. No bid means no sale.
    if not state.queue or row != state.queue[0]:
        return
    df = state.players
    name = df.loc[row, "Name"]
    if result == "Sold":
        team = state.leader
        if not team or state.bid < df.loc[row, "Base_Price_Lakhs"]:
            return
        if state.bid > team_summary().loc[team, "Remaining (L)"]:
            return
        df.loc[row, "Team"] = team
        df.loc[row, "Sold_Price_Lakhs"] = state.bid
        state.last_result = f"{name} sold to {team} for ₹{state.bid:,} L."
    else:
        if state.leader:
            return
        state.last_result = f"{name} went unsold."
    df.loc[row, "Status"] = result
    state.queue.pop(0)
    clear_bids()


def next_player(row):
    # A skipped player goes to the back and gets another turn.
    if state.queue and row == state.queue[0] and not state.leader:
        state.queue.pop(0)
        state.queue.append(row)


def finish_early():
    # Only pending rows change. Earlier purchases and balances stay intact.
    if not state.leader:
        df = state.players
        df.loc[df["Status"] == "Pending", "Status"] = "Unsold"
        state.queue = []
        state.last_result = "The remaining players were marked unsold."


def reset_auction():
    # Return to setup only after the user has confirmed the reset.
    for key in ["players", "purse", "queue", "leader", "bid", "last_result"]:
        del state[key]


# The same roster view is useful before the auction and after each sale.
def show_register(df):
    role = st.selectbox("Filter by role", ["All roles"] + ROLES)
    if role != "All roles":
        df = df[df["Role"] == role]
    count_label = "player" if len(df) == 1 else "players"
    st.caption(f"{len(df)} {count_label}  ·  Prices in lakhs  ·  Ratings out of 100")
    labels = {"Player_ID": "ID", "Base_Price_Lakhs": "Base (L)", "Sold_Price_Lakhs": "Sold (L)"}
    st.dataframe(df.rename(columns=labels), hide_index=True, width="stretch")
    with st.expander("Roster sources and player IDs"):
        st.write(
            "**Original roster · 26 December 2026**  ·  The starting pool combines the 2026–27 season's "
            "published selections. Local edits and additions may differ from these sources."
        )
        st.markdown(
            "- **JK** — [Ranji Trophy](https://www.bcci.tv/series/domestic/1ed6526b-dcb4-4c5c-8500-a782f5cf6fc2/ranji-trophy-elite-9238/squads), "
            "[Syed Mushtaq Ali Trophy](https://jkca.tv/assets/backend/uploade/ddca-document/2026/11/press/Syed_Mushtaq_Ali_Team_2026-27.pdf) "
            "or [Vijay Hazare Trophy](https://www.bcci.tv/series/domestic/ced75ae2-abed-493c-b104-54961536f0b8/vijay-hazare-trophy-elite-9249/squads) squads.\n"
            "- **CP** — Additional [JKCA senior camp](https://jkca.tv/assets/backend/uploade/ddca-document/2026/06/press/List_of_Players_for_the_Preparatory_camp_for_the_matches_against_MPCA.pdf) players. "
            "Irfan Ul Haq later registered with Puducherry.\n"
            "- **IP** — Additional J&K players on [IPL retention](https://www.dailyexcelsior.com/four-jk-cricketers-retained-two-released/) or "
            "[auction lists](https://ksportswatch.com/8-jammu-and-kashmir-players-shortlisted-for-ipl-2027-auction-irfan-ul-haq-also-makes-the-list/)."
        )
        st.caption(
            "Region indicates a cricketing base or home region. Paras Dogra is a guest player. "
            "JKCA lists two Sunil Kumars. The bowling styles distinguish them. "
            "All prices and ratings are fictional classroom values."
        )


def setup():
    if "start_error" in state:
        st.warning(state.pop("start_error"))
    try:
        data = CSV_FILE.read_bytes()
        df = read_players(data)
    except RosterError as error:
        st.error(str(error))
        st.caption("Check players.csv or restore a valid backup. No changes were made.")
        return
    except OSError:
        st.error("Cannot open players.csv. Check that it is beside app.py and readable.")
        return
    # Each team receives the entire amount entered, without dividing it by four.
    with st.container(border=True):
        left, right = st.columns([2, 3], gap="large")
        with left:
            st.subheader("Set the purse")
            purse = st.number_input("Starting purse per team (lakhs)", min_value=1,
                                    value=state.get("setup_purse", 500), step=1, key="start_amount")
            state.setup_purse = purse
            st.button("Start Auction", type="primary", width="stretch",
                      disabled=df.empty, on_click=start_auction, args=(data,))
        with right:
            st.subheader("Franchise budgets")
            for i in range(4):
                team, amount = st.columns([2, 1])
                team.markdown(f":{COLOURS[i]}[●]  **{TEAMS[i]}**")
                amount.write(f"₹{purse:,} L")
        if df.empty:
            st.info("Add a player using Manage players to start an auction.")
        elif purse < df["Base_Price_Lakhs"].min():
            st.warning("This purse is below every base price. No team will be able to bid.")
    with st.container(horizontal=True, vertical_alignment="center"):
        st.subheader("Player pool", width="stretch")
        st.button("Manage players", icon=":material/lock:", on_click=issue_code,
                  help="Add, edit or delete players with a one-time code from the Streamlit terminal.")
    st.caption("Base prices and ratings are simulated for this school project.")
    show_register(df)


def live_auction(summary):
    # The front of the queue supplies all the fields on the player card.
    row = state.queue[0]
    player = state.players.loc[row]
    base = int(player["Base_Price_Lakhs"])
    price = max(base, state.bid)
    bidding = bool(state.leader)
    with st.container(border=True):
        name, opening, current = st.columns([2, 1, 1])
        name.subheader(player["Name"])
        name.markdown(f":blue-badge[{player['Role']}]  {player['Region']}  ·  Rating {player['Rating']}/100")
        opening.metric("Base price", f"₹{base} L")
        if bidding:
            current.metric("Leader · " + state.leader, f"₹{price:,} L")
        else:
            current.metric("Highest bid", "No bids")

    # Each franchise has its own buttons. A team cannot outbid itself.
    cards = st.columns(4, border=True)
    for i in range(4):
        team = TEAMS[i]
        balance = summary.loc[team, "Remaining (L)"]
        with cards[i]:
            st.markdown(f":{COLOURS[i]}[●]  **{team}**")
            count = summary.loc[team, "Players"]
            st.metric(f"Purse left  ·  {count} bought", f"₹{balance:,} L")
            leading = team == state.leader
            st.button("Leading" if leading else "Bid at base", key=f"base_{row}_{i}",
                      width="stretch", disabled=bidding or balance < base,
                      on_click=place_bid, args=(row, team, 0))
            with st.container(horizontal=True, gap="xsmall"):
                for step in [10, 25]:
                    st.button(f"+{step} Lakhs", key=f"bid_{row}_{i}_{step}", width="stretch",
                              disabled=leading or balance < price + step,
                              on_click=place_bid, args=(row, team, step))

    # A live bid must be sold or cleared before the player can be passed over.
    sell, passed, skip, cancel = st.columns(4)
    sell.button("SOLD", type="primary", width="stretch", disabled=not bidding,
                key=f"sold_{row}", on_click=decide, args=(row, "Sold"))
    passed.button("UNSOLD", width="stretch", disabled=bidding,
                  key=f"unsold_{row}", on_click=decide, args=(row, "Unsold"))
    skip.button("Next Player", width="stretch", disabled=bidding or len(state.queue) == 1,
                key=f"next_{row}", on_click=next_player, args=(row,))
    cancel.button("Clear bids", width="stretch", disabled=not bidding, on_click=clear_bids)
    if not bidding and summary["Remaining (L)"].max() < base:
        st.warning("No team can afford this player. Choose UNSOLD to record the result.")
    elif bidding:
        st.caption("SOLD confirms the highest bid. Clear bids cancels this player's bids only.")
    else:
        st.caption("Raise from the base price or bid at base. Next Player moves this player to the back.")
    if state.last_result:
        st.info(state.last_result, icon=":material/history:")


# Pyplot uses one current figure on the server. Let one visitor draw at a time.
# Streamlit shares only this lock. Each visitor keeps a separate player table.
@st.cache_resource
def chart_lock():
    return Lock()


def draw_charts(summary, sold, unsold):
    # A bar chart compares franchise balances on the same scale.
    left, right = st.columns(2)
    fig = plt.figure(figsize=(6, 4))
    labels = ["Jammu\nKnights", "Kashmir\nSultans", "Chenab\nStrikers", "Pir Panjal\nRoyals"]
    balances = summary["Remaining (L)"]
    plt.bar(labels, balances, color=["#2563AB", "#00836D", "#DC7B21", "#7354BD"], width=0.6)
    plt.title("Remaining purse by franchise", pad=14, fontweight="bold")
    plt.xlabel("Franchise")
    plt.ylabel("Remaining purse (₹ lakhs)")
    plt.ylim(0, state.purse * 1.25)
    for i in range(4):
        plt.text(i, balances.iloc[i] + state.purse * 0.02, f"{balances.iloc[i]:,}", ha="center")
    plt.tight_layout()
    with left:
        st.pyplot(fig)
    plt.close(fig)

    # The pie shows decisions only. Avoid division by zero before the first one.
    fig = plt.figure(figsize=(6, 4))
    total = sold + unsold
    ring = {"width": 0.40, "edgecolor": "white"}
    if total > 0:
        plt.pie([sold, unsold], colors=["#00836D", "#E5AF56"], startangle=90,
                counterclock=False, wedgeprops=ring)
        plt.text(0, 0, f"{sold / total:.1%}\nsold", ha="center", va="center", fontsize=15)
        plt.legend([f"Sold ({sold})", f"Unsold ({unsold})"], loc="lower center",
                   bbox_to_anchor=(0.5, -0.18), ncol=2, frameon=False)
    else:
        plt.pie([1], colors=["#E2E8F0"], wedgeprops=ring)
        plt.text(0, 0, "No results\nyet", ha="center", va="center", fontsize=12)
    plt.xlim(-2.4, 2.4)
    plt.title("Sold vs. unsold players", pad=14, fontweight="bold")
    plt.tight_layout()
    with right:
        st.pyplot(fig)
        if state.queue:
            st.caption("The chart excludes pending players.")
    plt.close(fig)


def analysis(df, summary, sold, unsold):
    st.subheader("Franchise summary")
    st.dataframe(summary.reset_index(), hide_index=True, width="stretch")
    with chart_lock():
        draw_charts(summary, sold, unsold)
    # Combine two conditions with & to show only one franchise's purchases.
    st.subheader("Bought players")
    for team in TEAMS:
        bought = df[(df["Status"] == "Sold") & (df["Team"] == team)]
        st.write(f"**{team}**  ·  {len(bought)} bought")
        st.dataframe(bought[["Name", "Region", "Role", "Rating", "Sold_Price_Lakhs"]],
                     hide_index=True, width="stretch")


def auction():
    df = state.players
    summary = team_summary()
    sold = len(df[df["Status"] == "Sold"])
    unsold = len(df[df["Status"] == "Unsold"])
    pending = len(state.queue)
    st.progress((sold + unsold) / len(df),
                text=f"{sold} sold   ·   {unsold} unsold   ·   {pending} pending   ·   ₹{state.purse:,} L per team")
    # Draw charts only when requested so bidding stays quick.
    pages = ["Live auction", "Analysis", "Player register"]
    if not pending:
        pages = ["Analysis", "Player register"]
        # Offer the final file before rendering the charts. Every row is settled.
        st.download_button("Download Final Auction Data (CSV)", df.to_csv(index=False),
                           file_name="auction_results.csv", mime="text/csv",
                           type="primary", icon=":material/download:", on_click="ignore")
        st.success(f"Auction complete. {sold} sold and {unsold} unsold.")
    page = st.segmented_control("View", pages, default=pages[0], required=True,
                                label_visibility="collapsed")
    if page == "Live auction":
        live_auction(summary)
    elif page == "Player register":
        show_register(df)
    else:
        analysis(df, summary, sold, unsold)

    # A mid-auction file has a different name and can contain pending players.
    st.divider()
    if pending:
        st.download_button("Download progress (CSV)", df.to_csv(index=False),
                           file_name="auction_progress.csv", mime="text/csv",
                           icon=":material/download:", on_click="ignore")
    st.caption("Download before refreshing or resetting. Progress stays in this session only. L means lakh.")
    with st.expander("Auction controls"):
        if pending:
            st.button("Finish and mark all pending players unsold",
                      disabled=bool(state.leader), on_click=finish_early)
        confirm = st.checkbox("Discard this auction and return to setup")
        st.button("New auction", disabled=not confirm, on_click=reset_auction)


# 4. Only Streamlit serves the website. Running plain Python cannot open the editor.
def main():
    if not st.runtime.exists():
        raise SystemExit("Start the website using streamlit run app.py")
    st.set_page_config(page_title="Local Premier League", page_icon="🏏", layout="wide")
    with st.container(horizontal_alignment="center"):
        with st.container(width=1100):
            st.title("🏏 Local Premier League")
            st.markdown("Created by **Rajvir Kotwal (RajvirThePro)** and **Dhairyash Sharma (illuminati)**")
            st.caption("JAMMU & KASHMIR   ·   2026–27     |     CBSE Class 12 Informatics Practices (065)")
            if "players" in state:
                auction()
            elif state.get("managing", False):
                manage_players()
            else:
                setup()


if __name__ == "__main__":
    main()
