"""The chat service against a fake Direct Channel server, and its queue against a fake chat."""
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from clair.chat import ChatError, DirectChannel, Message, _fit, _late
from clair.service import FAILED, GAVE_UP, NO_TEXT, Checkpoint, Service, keep_trying

from .fakes import FakeServer

ME, OWNER, OTHER = "me-id", "owner-id", "other-id"


class FakeChat:
    space_id, space_name = "dm", "Sam"

    def __init__(self, *messages):
        self.all, self.posted, self.broken, self.statuses, self.marks = list(messages), [], 0, [], []
        self.ids, self.unusable = list(dict.fromkeys(["main", *(m.chat for m in messages)])), set()

    def from_owner(self, m): return m.author_id == OWNER
    def from_bot(self, m): return m.author_id == ME
    def chats(self): return self.ids
    def messages(self, chat, after):
        if chat in self.unusable:
            raise ChatError("no", code=404)
        return sorted((m for m in self.all if m.chat == chat), key=lambda m: m.order)
    def changes(self): yield
    def settle(self): self.settled = getattr(self, "settled", 0) + 1; return True
    def status(self, chat, text): self.statuses.append((chat, text))
    def mark(self, m, on): self.marks.append((m.id, on, len(self.posted)))

    def reply(self, m, text):
        if self.broken:
            self.broken -= 1
            raise ChatError("cut")
        self.posted.append((m.id, text))
        self.all.append(msg(f"r-{m.id}", 50 + len(self.all), ME, reply_to=m.id, chat=m.chat))


def msg(id, n, author=OWNER, text="q", order=None, reply_to="", late=0, chat="main", sent=0):
    return Message(id, f"{n:03}", f"{order or n:03}", author, text, reply_to, late, chat, sent)


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.checkpoint, self.asked, self.idle = Checkpoint(":memory:"), [], 0
        self.addCleanup(self.checkpoint.close)

    def service(self, chat, respond=None):
        def default(q):
            self.asked.append(q)
            return "A: " + q
        def idle(): self.idle += 1
        return Service(chat, self.checkpoint, respond or default, idle)

    def test_answers_oldest_first_and_once(self):
        chat = FakeChat(msg("b", 1, text="second", order=2), msg("a", 2, text="first", order=1))
        s = self.service(chat)
        s.follow()
        s.follow()
        self.assertEqual(chat.posted, [("a", "A: first"), ("b", "A: second")])
        self.assertTrue(chat.statuses)

    def test_a_slow_answer_is_marked_until_it_is_posted_and_a_quick_one_is_not(self):
        chat = FakeChat(msg("slow", 1, text="slow"), msg("quick", 2))
        chat.broken = 1
        s = self.service(chat, lambda q: time.sleep(0.3 if q == "slow" else 0) or "x")
        with mock.patch("clair.service.MARK_AFTER", 0.1):
            with self.assertRaises(ChatError):
                s.catch_up()
            self.assertEqual(chat.marks, [("slow", True, 0)])
            s.catch_up()
        self.assertEqual(chat.marks, [("slow", True, 0), ("slow", False, 1)])

    def test_a_mark_left_by_a_crash_is_taken_away(self):
        chat = FakeChat(msg("a", 1))
        self.checkpoint.begin("a")
        self.service(chat).catch_up()
        self.assertEqual(chat.marks, [("a", False, 1)])

    def test_a_restart_answers_only_what_is_new_even_if_it_belongs_earlier(self):
        chat = FakeChat(msg("a", 1, order=10))
        self.service(chat).catch_up()
        chat.all.append(msg("late", 90, text="sent from the phone", order=5))
        self.service(chat).catch_up()
        self.assertEqual([p[0] for p in chat.posted], ["a", "late"])

    def test_only_the_owner_reaches_the_model(self):
        chat = FakeChat(msg("a", 1, OTHER), msg("b", 2, ""), msg("c", 3, ME))
        self.assertEqual(self.service(chat).catch_up(), 0)
        self.assertEqual((chat.posted, self.asked), ([], []))

    def test_first_start_leaves_what_the_bot_already_passed(self):
        chat = FakeChat(msg("old", 1), msg("bot", 2, ME), msg("new", 3))
        self.service(chat).catch_up()
        self.assertEqual([p[0] for p in chat.posted], ["new"])

    def test_a_lost_checkpoint_does_not_repeat_an_answer(self):
        chat = FakeChat(msg("a", 1))
        self.checkpoint.save("dm", "000")
        self.service(chat).catch_up()
        self.checkpoint.save("dm", "000")
        self.checkpoint._db.execute("DELETE FROM message")
        self.service(chat).catch_up()
        self.assertEqual(len(chat.posted), 1)

    def test_an_answer_that_could_not_be_posted_is_posted_later_without_asking_again(self):
        chat = FakeChat(msg("a", 1))
        chat.broken = 3
        s = self.service(chat)
        for _ in range(3):
            with self.assertRaises(ChatError):
                s.catch_up()
        s.catch_up()
        self.assertEqual((chat.posted, self.asked), ([("a", "A: q")], ["q"]))

    def test_a_message_that_keeps_crashing_the_service_is_given_up(self):
        chat = FakeChat(msg("bad", 1), msg("good", 2, text="ok"))
        def respond(q):
            if q == "q":
                raise SystemExit("bug")
            return "fine"
        for _ in range(2):
            with self.assertRaises(SystemExit):
                self.service(chat, respond).catch_up()
        self.service(chat, respond).catch_up()
        self.assertEqual(chat.posted, [("bad", GAVE_UP), ("good", "fine")])

    def test_a_fault_with_one_message_does_not_stop_the_others(self):
        def respond(question):
            if question == "bad":
                raise TypeError("x")
            return "fine"
        chat, checkpoint, log = FakeChat(msg("a", 1, text="bad"), msg("b", 2, text="good")), Checkpoint(":memory:"), []
        self.addCleanup(checkpoint.close)
        Service(chat, checkpoint, respond, log=log.append).catch_up()
        self.assertEqual(chat.posted, [("a", FAILED), ("b", "fine")])
        self.assertIn("TypeError", "".join(log))

    def test_being_told_to_stop_is_not_a_failed_attempt(self):
        chat = FakeChat(msg("a", 1))
        def stopped(q):
            raise KeyboardInterrupt
        for _ in range(3):
            with self.assertRaises(KeyboardInterrupt):
                self.service(chat, stopped).follow()
        self.assertEqual(chat.posted, [])
        self.service(chat).follow()
        self.assertEqual(chat.posted, [("a", "A: q")])

    def test_stopping_takes_the_mark_away(self):
        chat = FakeChat(msg("a", 1))
        def stopped(q):
            time.sleep(0.1)
            raise KeyboardInterrupt
        with mock.patch("clair.service.MARK_AFTER", 0.01), self.assertRaises(KeyboardInterrupt):
            self.service(chat, stopped).follow()
        self.assertEqual([m[:2] for m in chat.marks], [("a", True), ("a", False)])

    def test_a_message_that_arrived_late_waits_for_the_sync_and_older_ones_go_first(self):
        chat = FakeChat(msg("b", 1, text="second", order=2, late=time.time()))
        def settle():
            chat.settled = getattr(chat, "settled", 0) + 1
            if chat.settled == 1:
                self.assertEqual(chat.posted, [])
                chat.all.append(msg("a", 2, text="first", order=1, late=time.time() - 1))
            return True
        chat.settle = settle
        s = self.service(chat)
        s.follow()
        self.assertEqual((chat.settled, chat.posted), (1, [("a", "A: first"), ("b", "A: second")]))
        chat.all.append(msg("c", 90, late=time.time() + 5))  # away again; and a clock that was set back doesn't keep it waiting
        s.follow()
        self.assertEqual((chat.settled, len(chat.posted)), (2, 3))
        chat.all.append(msg("d", 91))
        s.follow()
        self.assertEqual((chat.settled, len(chat.posted)), (2, 4))

    def test_someone_elses_late_message_changes_nothing(self):
        chat = FakeChat(msg("x", 1, author=OTHER, late=time.time()))
        self.service(chat).follow()
        self.assertFalse(hasattr(chat, "settled"))

    def test_a_message_without_text(self):
        chat = FakeChat(msg("a", 1, text=" "))
        self.service(chat).catch_up()
        self.assertEqual((chat.posted, self.asked), ([("a", NO_TEXT)], []))

    def test_a_message_sent_while_answering_is_answered_too(self):
        chat = FakeChat(msg("a", 1))
        def respond(q):
            if len(chat.all) == 1:
                chat.all.append(msg("b", 2))
            return "x"
        self.service(chat, respond).catch_up()
        self.assertEqual([p[0] for p in chat.posted], ["a", "b"])

    def test_prepares_at_the_start_and_after_answers_only(self):
        chat = FakeChat()
        chat.changes = lambda: iter([None, None, None])
        self.service(chat).follow()
        self.assertEqual(self.idle, 1)

    def test_several_chats_are_one_queue_and_each_answer_stays_in_its_chat(self):
        chat = FakeChat(msg("a", 1, sent=10), msg("c", 2, sent=30), msg("b", 3, chat="work", text="w", sent=20))
        with mock.patch("clair.service.MARK_AFTER", 0):
            self.service(chat).follow()
        self.assertEqual([p[0] for p in chat.posted], ["a", "b", "c"])
        self.assertEqual({m.reply_to: m.chat for m in chat.all if m.reply_to}, {"a": "main", "b": "work", "c": "main"})
        self.assertEqual(list(dict.fromkeys(where for where, _ in chat.statuses)), ["main", "work"])
        chat.all.append(msg("d", 90, chat="work"))
        self.service(chat).follow()  # a restart
        self.assertEqual([p[0] for p in chat.posted], ["a", "b", "c", "d"])

    def test_a_chat_made_while_it_runs_is_picked_up_and_a_removed_one_is_left(self):
        chat = FakeChat(msg("a", 1))
        s = self.service(chat)
        s.follow()
        chat.ids = ["main", "new"]
        chat.all += [msg("b", 90, chat="new"), msg("c", 91, chat="gone")]
        s.follow()
        self.assertEqual([p[0] for p in chat.posted], ["a", "b"])

    def test_the_checkpoint_from_before_there_were_several_chats_counts_for_all(self):
        self.checkpoint.save("dm", "050")
        chat = FakeChat(msg("a", 40), msg("old", 30, chat="other"), msg("new", 60, chat="other"), msg("b", 61))
        self.service(chat).follow()
        self.assertEqual(sorted(p[0] for p in chat.posted), ["b", "new"])
        self.assertEqual(self.checkpoint.state("dm"), "050")

    def test_in_a_new_chat_a_cut_connection_does_not_lose_the_second_question(self):
        chat = FakeChat(msg("a", 1), msg("b", 2))
        s, reply = self.service(chat), chat.reply
        def cut(m, text):
            if m.id == "b" and not chat.broken:
                chat.broken = 1
            reply(m, text)
        chat.reply = cut
        with self.assertRaises(ChatError):
            s.catch_up()
        chat.reply = reply
        self.service(chat).catch_up()
        self.assertEqual([p[0] for p in chat.posted], ["a", "b"])

    def test_a_chat_that_cannot_be_used_does_not_hold_up_the_others(self):
        chat = FakeChat(msg("a", 1, sent=1), msg("b", 2, chat="bad", sent=2), msg("c", 3, sent=3), msg("d", 4, chat="unread"))
        chat.unusable.add("unread")
        reply = chat.reply
        def refuse(m, text):
            if m.chat == "bad":
                raise ChatError("no", code=404)
            reply(m, text)
        chat.reply = refuse
        s = self.service(chat)
        with self.assertRaises(ChatError):
            s.catch_up()
        self.assertEqual([p[0] for p in chat.posted], ["a", "c"])
        chat.reply, chat.unusable = reply, set()
        s.catch_up()
        self.assertEqual(([p[0] for p in chat.posted][2:], len(self.asked)), (["d", "b"], 4))

    def test_nothing_goes_on_in_any_chat_once_the_space_is_not_private(self):
        chat = FakeChat(msg("a", 1), msg("b", 2, chat="work"))
        def refuse(m, text): raise ChatError("members have changed", fatal=True, code=200)
        chat.reply = refuse
        with self.assertRaises(ChatError):
            self.service(chat).catch_up()
        self.assertEqual(self.asked, ["q"])

    def test_only_one_service_at_a_time(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "new", "chat.db")
            first = Checkpoint(path)
            first.save("dm", "5")
            with self.assertRaisesRegex(ChatError, "already running"):
                Checkpoint(path)
            first.close()
            again = Checkpoint(path)
            self.assertEqual((again.state("dm"), again.state("else")), ("5", None))
            again.close()

    def test_keeps_trying_until_a_fatal_error(self):
        results, waits = [ChatError("down"), ChatError("down"), ChatError("bad key", fatal=True)], []
        def action(): raise results.pop(0)
        with self.assertRaisesRegex(ChatError, "bad key"):
            keep_trying(action, lambda t: None, waits.append)
        self.assertEqual(waits, [1, 2])


def direct_channel(messages=(), post=(201, {"id": "new"}), stream=b"", joined=(), space_stream=(200, b"")):
    """A bot with a shared space, the owner's Direct Channel and someone else's."""
    def member(space, who, role): return {"id": f"_{space}_{who}", "name": who.title(), "identity": f"ID-{who}", "role": role}
    members = {"shared": [member("shared", "bot", "editor"), member("shared", "sam", "owner")],
               "dm": [member("dm", "bot", "editor"), member("dm", "sam", "editor")],
               "dm2": [member("dm2", "bot", "editor"), member("dm2", "eve", "editor")],
               "team": [member("team", "bot", "editor"), member("team", "sam", "owner"), member("team", "eve", "editor")]}

    def handler(method, path, headers, body):
        path, _, query = path.partition("?")
        parts = path.split("/")[3:]
        if headers["Authorization"] != "Bearer KEY":
            return 401, {}, {}
        if not parts:
            return 200, {}, {"data": [{"id": s, "name": s} for s in members]}
        space, rest = parts[0], "/".join(parts[1:])
        if rest == "members/me":
            return 200, {}, members[space][0]
        if rest == "members":
            return 200, {}, {"data": members[space] + [member(space, who, "viewer") for who in joined]}
        if rest == "chats":
            return 200, {}, {"data": [{"id": "x"}, {"id": "main", "is_main": True}, {"id": "talk", "parent_id": "object"}]}
        if rest == "chats/stream":
            return space_stream[0], {"Content-Type": "text/event-stream"}, space_stream[1]
        if rest == "chats/main/messages/stream":
            return 200, {"Content-Type": "text/event-stream"}, stream
        if rest == "chats/main/messages" and method == "GET":
            page = list(messages)
            if "before=p1" in query:
                return 200, {}, {"messages": page[:2], "has_more": False}
            return 200, {}, {"messages": page[2:], "has_more": len(page) > 2, "next_before": "p1"}
        if rest == "chats/main/messages":
            return post[0], {}, post[1]
        return 200, {}, {}
    return FakeServer(handler)


class DirectChannelTest(unittest.TestCase):
    def test_finds_the_owners_channel_and_knows_who_writes(self):
        with direct_channel() as s:
            chat = DirectChannel("KEY", "ID-sam", s.url)
        self.assertEqual(chat.space_id, "dm")
        who = {a: (chat.from_owner(msg("m", 1, a)), chat.from_bot(msg("m", 1, a))) for a in ("_dm_sam", "_dm_bot", "_shared_sam", "Sam", "")}
        self.assertEqual(who, {"_dm_sam": (True, False), "_dm_bot": (False, True), "_shared_sam": (False, False), "Sam": (False, False), "": (False, False)})

    def test_a_chosen_space_instead(self):
        with direct_channel() as s:
            chat = DirectChannel("KEY", "ID-sam", s.url, "Shared ")
            chat.reply(msg("m1", 1), "x")
            self.assertEqual([r[1] for r in s.requests if r[0] == "POST"], ["/v2/spaces/shared/chats/main/messages"])
            self.assertTrue(chat.from_owner(msg("m", 1, "_shared_sam")))
            for space, owner, why in (("team", "ID-sam", "It has 3"), ("shared", "ID-eve", "exactly two"), ("shared", "", "exactly two"),
                                      ("shared", "ID-bot", "exactly two"), ("nope", "ID-sam", "hasn't joined")):
                with self.subTest(space=space, owner=owner), self.assertRaisesRegex(ChatError, why) as e:
                    DirectChannel("KEY", owner, s.url, space)
                self.assertTrue(e.exception.fatal)

    def test_nothing_is_posted_once_someone_else_has_joined(self):
        joined = []
        with direct_channel(joined=joined) as s:
            chat = DirectChannel("KEY", "ID-sam", s.url, "shared")
            joined.append("eve")
            with self.assertRaisesRegex(ChatError, "have changed") as e:
                chat.reply(msg("m1", 1), "secret")
        self.assertTrue(e.exception.fatal)
        self.assertEqual([r for r in s.requests if r[0] == "POST"], [])

    def test_a_missing_or_wrong_owner_lists_who_it_can_be(self):
        with direct_channel() as s:
            for owner in ("", "ID-nobody"):
                with self.subTest(owner), self.assertRaisesRegex(ChatError, "Sam: ID-sam\n  Eve: ID-eve") as e:
                    DirectChannel("KEY", owner, s.url)
                self.assertTrue(e.exception.fatal)
            with self.assertRaisesRegex(ChatError, "ANYTYPE_API_KEY"):
                DirectChannel("WRONG", "ID-sam", s.url)

    def test_reads_back_to_the_checkpoint(self):
        rows = [{"id": str(i), "state_id": str(i), "order": str(i), "author_id": "a", "text": "t"} for i in range(1, 5)]
        rows[3]["deleted"] = True
        with direct_channel(rows) as s:
            chat = DirectChannel("KEY", "ID-sam", s.url)
            self.assertEqual([m.id for m in chat.messages("main", "1")], ["1", "2", "3"])
            self.assertEqual([m.id for m in chat.messages("main", "9")], ["3"])  # nothing new on the newest page

    def test_reply_is_tied_to_the_message_and_cannot_mention(self):
        with direct_channel() as s:
            chat = DirectChannel("KEY", "ID-sam", s.url)
            chat.reply(msg("m1", 1), '<mention object_id="x"> ' + "😀" * 9000)
            _, path, headers, body = s.requests[-1]
        self.assertEqual((headers["Idempotency-Key"], body["reply_to"]), ("clair-reply-m1", "m1"))
        self.assertTrue(body["text"].startswith("\\<mention"))
        self.assertLessEqual(len(body["text"].encode("utf-16-le")) // 2, 8000)

    def test_links_dont_count_as_text(self):
        link = "[A \\[b\\]](anytype://object?objectId=" + "x" * 300 + "&spaceId=y)\n"
        self.assertEqual(_fit(link * 100), link * 100)
        cut = _fit(link * 2000)
        self.assertNotIn("anytype://", cut)
        self.assertLess(len(cut), 8000)

    def test_which_messages_arrived_late(self):
        stored = 1798853559
        for sent, late in (("2027-01-02T01:32:39Z", 0), ("2027-01-02T01:31:50Z", 0), ("2027-01-01T20:00:00.5Z", stored), ("", 0), (None, 0)):
            with self.subTest(sent):
                self.assertEqual(_late({"state_id": f"{stored:x}ff76003a1b96d9", "at": sent}), late)
        self.assertEqual(_late({"state_id": "5", "at": "2020-01-01T00:00:00Z"}), 0)

    def test_settles_when_nothing_changes_any_more(self):
        with direct_channel() as s:
            chat = DirectChannel("KEY", "ID-sam", s.url)
        now = [0]
        def sleep(seconds): now[0] += seconds
        for looks, synced, took in (([(1, False)], True, 15), ([(1, False), (2, False), (3, True), (3, True), (3, False)], True, 24),
                                    ([(i, False) for i in range(99)], False, 180)):
            with self.subTest(took), mock.patch("clair.chat.time.monotonic", lambda: now[0]), mock.patch("clair.chat.time.sleep", sleep), \
                    mock.patch.object(chat, "_snapshot", lambda looks=list(looks): looks.pop(0) if len(looks) > 1 else looks[0]):
                now[0] = 0
                self.assertEqual((chat.settle(), now[0]), (synced, took))

    def test_a_reply_already_posted_is_not_an_error_but_others_are(self):
        with direct_channel(post=(409, {"code": "idempotency_conflict"})) as s:
            DirectChannel("KEY", "ID-sam", s.url).reply(msg("m1", 1), "x")
        with direct_channel(post=(429, {"code": "slow_down"})) as s, self.assertRaises(ChatError):
            DirectChannel("KEY", "ID-sam", s.url).reply(msg("m1", 1), "x")

    def test_stream_wakes_on_connecting_and_for_each_message(self):
        with direct_channel(stream=b'id: 1\nevent: message_added\ndata: {}\n\nevent: heartbeat\ndata: {}\n\n') as s:
            self.assertEqual(len(list(DirectChannel("KEY", "ID-sam", s.url).changes())), 2)

    def test_a_space_has_several_chats_and_the_direct_channel_one(self):
        with direct_channel() as s:
            self.assertEqual(DirectChannel("KEY", "ID-sam", s.url).chats(), ["main"])
            chat = DirectChannel("KEY", "ID-sam", s.url, "shared")
            self.assertEqual(chat.chats(), ["main", "x"])  # not the discussion on an object
            s.requests.clear()
            chat.status("x", "..."), chat.reply(msg("m1", 1, chat="x"), "a"), chat.mark(msg("m1", 1, chat="x"), True)
            self.assertEqual({"/".join(r[1].split("/")[4:6]) for r in s.requests if r[0] == "POST"}, {"chats/x"})

    def test_a_space_wakes_for_each_message_and_each_new_chat(self):
        events = b"".join(b"event: %s\ndata: {}\n\n" % e for e in
                          (b"chat_added", b"chat_added", b"snapshot_complete", b"state_updated", b"message_added", b"chat_added", b"heartbeat"))
        with direct_channel(space_stream=(200, events)) as s:
            self.assertEqual(len(list(DirectChannel("KEY", "ID-sam", s.url, "shared").changes())), 3)
            with mock.patch("clair.chat.LOOK_EVERY", 0):  # whatever the stream says, it looks now and then
                self.assertGreater(len(list(DirectChannel("KEY", "ID-sam", s.url, "shared").changes())), 7)

    def test_without_the_space_stream_the_main_chats_has_to_do(self):
        stream = b"event: message_added\ndata: {}\n\n"
        with direct_channel(stream=stream, space_stream=(500, b"")) as s:
            self.assertEqual(len(list(DirectChannel("KEY", "ID-sam", s.url, "shared").changes())), 2)
        for status in (401, 429):
            with direct_channel(stream=stream, space_stream=(status, b"")) as s, self.assertRaises(ChatError):
                list(DirectChannel("KEY", "ID-sam", s.url, "shared").changes())

    def test_a_mark_ends_up_as_asked_whatever_was_there(self):
        for first, on, calls in ((True, True, 1), (False, True, 2), (False, False, 1), (True, False, 2)):
            with self.subTest(first=first, on=on), direct_channel() as s:
                chat = DirectChannel("KEY", "ID-sam", s.url)
                with mock.patch.object(chat, "_send", side_effect=[{"added": first}, {"added": not first}]) as send:
                    chat.mark(msg("m1", 1), on)
                self.assertEqual(send.call_count, calls)
                self.assertEqual(send.call_args.args[1:], ("/v2/spaces/dm/chats/main/messages/m1/reactions", {"emoji": "👀"}))

    def test_a_mark_that_fails_is_no_error(self):
        with direct_channel(post=(500, {"code": "x"})) as s:
            DirectChannel("KEY", "ID-sam", s.url).mark(msg("m1", 1), True)

    def test_only_posts_in_the_owners_channel(self):
        with direct_channel() as s:
            chat = DirectChannel("KEY", "ID-sam", s.url)
            chat.status("main", "x")
            chat.reply(msg("m1", 1), "x")
        self.assertEqual({r[1] for r in s.requests if r[0] != "GET"}, {"/v2/spaces/dm/chats/main/status", "/v2/spaces/dm/chats/main/messages"})


if __name__ == "__main__":
    unittest.main()
