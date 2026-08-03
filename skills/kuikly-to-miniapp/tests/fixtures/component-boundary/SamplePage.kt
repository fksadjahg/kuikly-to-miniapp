package fixture

@Page("sample")
class SamplePage : Pager() {
    override fun body(): ViewBuilder {
        return {
            View {
                FriendCard {
                    attr {
                        friend = currentFriend
                    }
                    event {
                        onClick = { openFriend(currentFriend) }
                    }
                }
                SearchBar {
                    event {
                        onSearch = { keyword -> search(keyword) }
                    }
                }
                View {
                    Text { }
                }
            }
        }
    }
}

class FriendCard : ComposeView<FriendCardAttr, FriendCardEvent>() {
    override fun body(): ViewBuilder = { View { Text { } } }
}

class SearchBar : ComposeView<SearchBarAttr, SearchBarEvent>() {
    override fun body(): ViewBuilder = { View { Input { } } }
}
