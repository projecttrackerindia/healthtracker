"""Back everywhere (8 Dec 2026): the Android Back button and browser Back close what is on top, in order, and never
leave Urban Health while something is open. Checked on phones by the harness crawl; these keep the pieces in place."""
from pathlib import Path

UH = (Path(__file__).resolve().parent.parent / "web" / "uh.html").read_text(encoding="utf-8")


def test_sheets_and_questions_get_a_history_entry_and_back_closes_them():
    assert "const ovLive=()=>[...document.querySelectorAll('body>.sheetx,body>.uhdlg')]" in UH
    assert "_ps({ovo:el.__ovh,ovl:el.__ovh,hid:++OVH.h},'')" in UH          # one entry per sheet or question
    assert "const b=el.querySelector('.hd [data-x]')||el.querySelector('.uhdn')" in UH   # Back = Close / Cancel
    # registered before every other Back handler, so a page underneath is not changed while a sheet closes
    i = UH.index("addEventListener('popstate',e=>{OVH.inPop=true")
    assert all(i < UH.index(x) for x in ("addEventListener('popstate',()=>{if(VC", "addEventListener('popstate',()=>{if(EYEF)",
                                         "addEventListener('popstate',()=>{if(BODYF)", "window.addEventListener('popstate',()=>{if($('#layer .page'))"))


def test_closing_with_the_apps_own_buttons_takes_the_entries_back():
    assert "function closeL(){if(window.histAfterClose)histAfterClose('close');" in UH
    assert "function navBack(){if(window.histAfterClose)histAfterClose('back');NAV.pop();" in UH
    assert "(st.uhx&&!document.querySelector('#layer .page'))" in UH               # stale entries are stepped over


def test_pages_opened_without_a_trail_still_close_on_back():
    assert "else if(!cpg&&!IOSW)try{history.pushState({uhx:1},'')}catch(_){}" in UH


def test_back_from_another_tab_comes_home_first():
    assert "return _ps({tabx:1,ovl:0,hid:++OVH.h},t,u)" in UH and "homeIfBase()" in UH
    assert "if(!IOSW&&!(history.state&&history.state.tabx)&&S.tab!=='summary'" in UH   # opened from a link on a tab


def test_iphone_keeps_its_own_edge_swipe():
    assert "if(!IOSW){const _ps=history.pushState.bind(history)" in UH


def test_consent_page_never_pops_up_over_something_open():
    assert "localStorage.getItem('uh-perms-later')" in UH and "localStorage.setItem('uh-perms-later'" in UH
    assert "if((n||0)<3)setTimeout(()=>permsGate((n||0)+1,next),1500)" in UH
