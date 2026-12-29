from quartett.deck import find_decks


def test_incomplete_quartets_are_left_out(cards_path):
    (deck,) = find_decks(cards_path)
    assert deck.name.startswith("Top 100 Raids")
    assert len(deck.quartets) == 24
    assert 2 not in deck.quartets
    card = deck.quartets[7][1]
    assert (card.code, card.name) == ("7B", "Some_Player 7-1.1234")


def test_folder_of_one_deck(cards_path):
    (folder,) = cards_path.iterdir()
    assert len(find_decks(folder)) == 1


def test_missing_and_unrelated_folders(tmp_path):
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "notes.png").touch()
    assert find_decks(tmp_path) == []
    assert find_decks(tmp_path / "missing") == []
