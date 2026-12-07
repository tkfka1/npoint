from npoint import judge as J


def test_login_redirect():
    assert J.judge("https://nid.naver.com/nidlogin.login", "") == J.LOGIN

def test_texts():
    u = "https://campaign2.naver.com/npay/v2/click-point/?eventId=x"
    assert J.judge(u, "잘못된 접근입니다") == J.BLOCKED
    assert J.judge(u, "적립 기간이 아닙니다") == J.ENDED
    assert J.judge(u, "이벤트당 1회만 적립 가능") == J.ALREADY
    assert J.judge(u, "포인트가 적립되었습니다") == J.CLAIMED
    assert J.judge(u, "???") == J.UNKNOWN


def test_pre_click_text_is_not_success():
    u = "https://campaign2.naver.com/npay/v2/click-point/?eventId=x"
    t = "다음 페이지에서 3초 이상 머물러야 네이버페이 포인트 1원이 적립돼요. 포인트 받기"
    assert J.judge(u, t) == J.UNKNOWN
    assert J.has_claim_button(t)


def test_parse_history():
    from npoint.clicker import parse_history
    t = ("내 포인트 12,345원 ... 날짜 12.07 미션 +1원 시간 20:22 이벤트적립 즉시적립 +15원 시간 20:18 이벤트적립 "
         "구매 +500원 시간 09:00 구매적립 옛것 +15원 시간 08:00 이벤트적립 날짜 12.04 +9원 시간 21:00 이벤트적립")
    assert parse_history(t, "12/07", "20:18") == {"earned": 16, "entries": 2, "balance": 12345}
