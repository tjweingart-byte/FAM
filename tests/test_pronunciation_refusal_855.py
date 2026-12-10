"""§855: an admin's refused respelling names its real reason.

"OpenAI = Open-A-I" was refused with "a name needs a capital letter and no
digits, and a respelling is letters, spaces and hyphens" - both true of it.
The real reason: it is the name's own letters, and the voice would say it the
same way. The admin could not see what to change."""
import pytest

import pronunciation


@pytest.mark.parametrize("say", ["Open-A-I", "Open A I", "open-ai"])
def test_own_letters_says_so(say):
    assert pronunciation.clean("OpenAI", say) is None
    why = pronunciation.refusal("OpenAI", say)
    assert "own letters" in why and "oh-pen ay EYE" in why


def test_suggested_respelling_is_accepted():
    assert pronunciation.clean("OpenAI", "oh-pen ay EYE") == ("OpenAI", "oh-pen ay EYE")


def test_each_reason_is_its_own():
    assert "capital" in pronunciation.refusal("openai", "oh-pen")
    assert "letters, spaces and hyphens only" in pronunciation.refusal("OpenAI", "oh 1")
    assert "Type both" in pronunciation.refusal("OpenAI", "")
    assert "looks like a respelling" in pronunciation.refusal("troo-HEE-yoh", "Trujillo")


def test_set_raises_the_specific_reason(tmp_path, monkeypatch):
    lex = pronunciation.Lexicon.__new__(pronunciation.Lexicon)
    with pytest.raises(ValueError, match="own letters"):
        pronunciation.Lexicon.set(lex, "OpenAI", "Open-A-I")
