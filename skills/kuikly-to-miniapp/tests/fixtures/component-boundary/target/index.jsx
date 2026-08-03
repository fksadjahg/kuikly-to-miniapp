/*
 * Kuikly 来源：tests/fixtures/component-boundary/SamplePage.kt
 * 迁移职责：组合样例页的主内容区，并验证 preserve 组件边界在目标页中被正确引用。
 */
import { View } from '@tarojs/components';
import FriendCard from './friend-card';
import SearchBar from './search-bar';

// 渲染说明：该样例页只负责挂载两个子组件，供组件边界覆盖率校验读取 JSX 引用关系。
export default function SamplePage() {
    return (
        <View>
            <FriendCard />
            <SearchBar />
        </View>
    );
}
