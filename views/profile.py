"""我的画像：首次使用时填写一次，修改后对全部岗位重新判定。"""
import streamlit as st

import demo
import store
import ui

first = not store.has_profile()
profile = store.load_profile()

if first:
    ui.page_header("Welcome to JobSieve", "Hong Kong postings often say “fluent Cantonese”, “permanent residents only” or "
                   "“no visa sponsorship”. Before you apply, JobSieve shows which requirements actually block you, "
                   "quotes the posting, and suggests what to ask HR when the wording is unclear.")
    st.markdown('''<div class="js-steps">
      <div class="js-step"><span class="no">1</span><span class="t">Tell us about you</span><div class="d">Residency, visa, Cantonese, graduation year: 30 seconds</div></div>
      <div class="js-step"><span class="no">2</span><span class="t">Paste a job description</span><div class="d">Get a result with evidence from the posting</div></div>
      <div class="js-step"><span class="no">3</span><span class="t">Apply on schedule</span><div class="d">Deadlines and suggested dates, exportable to your calendar</div></div>
    </div>''', unsafe_allow_html=True)
else:
    ui.page_header("My profile", "JobSieve uses these answers to decide whether a job's hard requirements block you. "
                   "Saving rechecks all your jobs.")
st.caption("Your profile stays on this machine and is never sent to the model.")

with st.form("profile"):
    c1, c2 = st.columns(2)
    residency = c1.radio("Hong Kong residency", ["non_permanent", "permanent"], horizontal=True,
                         index=["non_permanent", "permanent"].index(profile["residency"]),
                         format_func={"non_permanent": "Non-permanent (student visa / IANG)",
                                      "permanent": "HK permanent resident"}.get)
    needs = c2.radio("Work visa", [True, False], horizontal=True,
                     index=0 if profile["needs_sponsorship"] else 1,
                     format_func={True: "Needs employer sponsorship", False: "Not needed"}.get)
    c3, c4 = st.columns(2)
    cantonese = c3.radio("Cantonese", ["none", "limited", "fluent"], horizontal=True,
                         index=["none", "limited", "fluent"].index(profile["cantonese"]),
                         format_func={"none": "None", "limited": "Basic", "fluent": "Fluent"}.get)
    grad = c4.number_input("Degree award year", 2024, 2032, int(profile["graduation_year"]))
    st.markdown("**Scheduling**")
    c5, c6 = st.columns(2)
    rolling = c5.slider("For jobs without a deadline, apply within (days)", 3, 30, int(profile["rolling_days"]))
    per_day = c6.slider("Maximum applications per day", 1, 6, int(profile["per_day"]))
    saved = st.form_submit_button("Save" if not first else "Save and start", type="primary")

if saved:
    new = {**profile, "residency": residency, "needs_sponsorship": needs, "cantonese": cantonese,
           "mandarin": "fluent", "graduation_year": int(grad), "rolling_days": rolling, "per_day": per_day}
    before = ui.my_jobs(profile) if not first else None
    store.save_profile(new)
    if first:
        st.switch_page("views/add_job.py")
    after = ui.my_jobs(new)
    changed = 0
    if before is not None and len(before):
        changed = int((before.set_index("id")["sys_verdict"] != after.set_index("id")["sys_verdict"]).sum())
    st.success(f"Saved. Rechecked {len(after)} job(s) against your new profile"
               + (f"; {changed} result(s) changed." if changed else "; no results changed."))
    profile = new

if not first:
    ui.sidebar_footer(profile)
