"""Local Premier League | CBSE Class 12 Informatics Practices (065)."""

import os
from threading import Lock

import streamlit as st
import pandas as pd
import matplotlib.pyplot as plt

# The CSV stays unchanged. Each browser session has its own auction.
st.set_page_config(page_title="Local Premier League", page_icon="🏏", layout="wide")
TEAMS = ["Jammu Knights", "Kashmir Sultans", "Chenab Strikers", "Pir Panjal Royals"]
COLOURS = ["blue", "green", "orange", "violet"]
ROLES = ["Batter", "Bowler", "All-Rounder", "Wicketkeeper"]
state = st.session_state


# Read the file next to this script, even when launched from another folder.
def load_players():
    path = os.path.join(os.path.dirname(__file__), "players.csv")
    try:
        df = pd.read_csv(path)
    except (OSError, ValueError, pd.errors.ParserError):
        st.error("Cannot read players.csv. Check that it is beside app.py and is a valid CSV.")
        st.stop()

    columns = ["Player_ID", "Name", "Region", "Role", "Base_Price_Lakhs", "Rating"]
    if list(df.columns) != columns or df.empty or df.isna().any().any():
        st.error("Use the six original column headings and fill in every player detail.")
        st.stop()

    # Check each column before using a value as a price, ID or label.
    for col in ["Player_ID", "Name", "Region", "Role"]:
        df[col] = df[col].astype(str).str.strip()
        if df[col].eq("").any() or df[col].str.startswith(("=", "+", "-", "@")).any():
            st.error("Use plain text in the " + col + " column.")
            st.stop()
    if not df["Player_ID"].is_unique or not df["Role"].isin(ROLES).all():
        st.error("Check for duplicate IDs or invalid player roles.")
        st.stop()
    for col, low in [("Base_Price_Lakhs", 20), ("Rating", 0)]:
        values = pd.to_numeric(df[col], errors="coerce")
        if not values.between(low, 100).all() or (values % 1 != 0).any():
            st.error(f"{col} must contain whole numbers from {low} to 100.")
            st.stop()
        df[col] = values.astype(int)
    return df


# All bids are in whole lakhs. A blank leader means bidding has not opened.
def clear_bids():
    state.leader = ""
    state.bid = 0


def start_auction(roster):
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
    st.caption(f"{len(df)} players  ·  Prices in lakhs  ·  Ratings out of 100")
    labels = {"Player_ID": "ID", "Base_Price_Lakhs": "Base (L)", "Sold_Price_Lakhs": "Sold (L)"}
    st.dataframe(df.rename(columns=labels), hide_index=True, width="stretch")
    with st.expander("Roster sources and player IDs"):
        st.write(
            "**26 December 2026**  ·  The pool combines the 2026–27 season's "
            "published selections. Each player appears once, with one main role."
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
    df = load_players()
    # Each team receives the entire amount entered, without dividing it by four.
    with st.container(border=True):
        left, right = st.columns([2, 3], gap="large")
        with left:
            st.subheader("Set the purse")
            purse = st.number_input("Starting purse per team (lakhs)", min_value=1,
                                    value=500, step=1, key="start_amount")
            st.button("Start Auction", type="primary", width="stretch",
                      on_click=start_auction, args=(df,))
        with right:
            st.subheader("Franchise budgets")
            for i in range(4):
                team, amount = st.columns([2, 1])
                team.markdown(f":{COLOURS[i]}[●]  **{TEAMS[i]}**")
                amount.write(f"₹{purse:,} L")
        if purse < df["Base_Price_Lakhs"].min():
            st.warning("This purse is below every base price. No team will be able to bid.")
    st.subheader("Player pool")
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


# Streamlit runs this section again whenever a button changes the auction.
with st.container(horizontal_alignment="center"):
    with st.container(width=1100):
        st.title("🏏 Local Premier League")
        st.markdown("Created by **Rajvir Kotwal (RajvirThePro)** and **Dhairyash Sharma (illuminati)**")
        st.caption("JAMMU & KASHMIR   ·   2026–27     |     CBSE Class 12 Informatics Practices (065)")
        if "players" not in state:
            setup()
        else:
            auction()
