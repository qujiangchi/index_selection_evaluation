import logging
import random
from collections import deque

import numpy as np
from tensorflow.keras import models, layers, optimizers

from selection.index import Index
from selection.selection_algorithm import SelectionAlgorithm

DEFAULT_PARAMETERS = {
    "budget_MB": 500,
    "max_indexes": 15,
    "max_index_width": 2,
    "dqn_learning_rate": 0.001,
    "dqn_gamma": 0.99,
    "dqn_epsilon": 1.0,
    "dqn_epsilon_decay": 0.995,
    "dqn_epsilon_min": 0.01,
    "dqn_batch_size": 32,
    "dqn_memory_size": 2000,
    "dqn_update_target_every": 10,
    "dqn_episodes": 100
}


class ReinforcementLearningAlgorithm(SelectionAlgorithm):
    """
    Reinforcement Learning Algorithm for index selection.
    
    This algorithm uses Deep Q-Network (DQN) to learn optimal index configurations
    based on workload characteristics and cost feedback.
    
    Algorithm Flowchart:
    ```mermaid
    graph TD
        A[Start] --> B[Initialize DQN Agent];
        B --> C[Reset Environment];
        C --> D[Generate Initial State];
        D --> E[Select Action];
        E --> F[Execute Action];
        F --> G[Calculate Reward];
        G --> H[Store Experience];
        H --> I[Train DQN Model];
        I --> J{Episode Complete?};
        J -->|No| D;
        J -->|Yes| K[Return Best Indexes];
        K --> L[End];
    ```
    """
    def __init__(self, database_connector, parameters):
        SelectionAlgorithm.__init__(
            self, database_connector, parameters, DEFAULT_PARAMETERS
        )
        # DQN parameters
        self.learning_rate = self.parameters["dqn_learning_rate"]
        self.gamma = self.parameters["dqn_gamma"]
        self.epsilon = self.parameters["dqn_epsilon"]
        self.epsilon_decay = self.parameters["dqn_epsilon_decay"]
        self.epsilon_min = self.parameters["dqn_epsilon_min"]
        self.batch_size = self.parameters["dqn_batch_size"]
        self.memory = deque(maxlen=self.parameters["dqn_memory_size"])
        self.update_target_every = self.parameters["dqn_update_target_every"]
        self.episodes = self.parameters["dqn_episodes"]
        
        # Budget constraints
        self.budget_MB = self.parameters["budget_MB"]
        self.max_indexes = self.parameters["max_indexes"]
        self.max_index_width = self.parameters["max_index_width"]
        
        # Initialize DQN models
        self.model = None
        self.target_model = None
        self.training_step = 0
        
        # Best indexes found
        self.best_indexes = []
        self.best_cost = float('inf')
    
    def _calculate_best_indexes(self, workload):
        """
        Calculates the best indexes using DQN reinforcement learning.
        使用 DQN 强化学习计算最佳索引。
        """
        logging.info("Start reinforcement learning index selection algorithm")
        
        # Get all potential indexes from workload
        self.potential_indexes = workload.potential_indexes()
        self.num_potential_indexes = len(self.potential_indexes)
        logging.info(f"Found {self.num_potential_indexes} potential indexes")
        
        # Initialize DQN models
        self._initialize_dqn()
        
        # Train the DQN agent
        for episode in range(self.episodes):
            # Reset environment for new episode
            current_indexes = set()
            
            # Calculate initial cost without any indexes
            initial_cost = self.cost_evaluation.calculate_cost(workload, current_indexes)
            logging.debug(f"Episode {episode+1}/{self.episodes}, Initial cost: {initial_cost}")
            
            # Episode loop
            done = False
            episode_reward = 0
            
            while not done:
                # Generate current state
                state = self._generate_state(workload, current_indexes)
                
                # Select action
                action = self._select_action(state, current_indexes)
                
                # Execute action
                new_indexes, action_result = self._execute_action(action, current_indexes)
                
                # Calculate new cost and reward
                new_cost = self.cost_evaluation.calculate_cost(workload, new_indexes)
                reward = self._calculate_reward(initial_cost, new_cost, action_result)
                
                # Check if episode is done
                done = self._check_done(new_indexes, episode)
                
                # Store experience in memory
                self._remember(state, action, reward, self._generate_state(workload, new_indexes), done)
                
                # Train model
                self._replay()
                
                # Update target network
                self._update_target_model()
                
                # Update current state
                current_indexes = new_indexes
                episode_reward += reward
                
                # Update best indexes if current cost is lower
                if new_cost < self.best_cost:
                    self.best_cost = new_cost
                    self.best_indexes = list(current_indexes)
                    logging.debug(f"New best cost: {self.best_cost}, Best indexes: {self.best_indexes}")
            
            # Decay epsilon
            if self.epsilon > self.epsilon_min:
                self.epsilon *= self.epsilon_decay
                self.epsilon = max(self.epsilon_min, self.epsilon)
            
            logging.info(f"Episode {episode+1}/{self.episodes} completed, Reward: {episode_reward:.2f}, Best cost: {self.best_cost}")
        
        logging.info(f"Reinforcement learning completed. Best indexes: {self.best_indexes}")
        return self.best_indexes
    
    def _initialize_dqn(self):
        """
        Initialize the DQN models (main and target).
        初始化 DQN 模型（主模型和目标模型）。
        """
        state_size = self._get_state_size()
        action_size = self._get_action_size()
        
        # Main model
        self.model = self._build_model(state_size, action_size)
        
        # Target model
        self.target_model = self._build_model(state_size, action_size)
        self.target_model.set_weights(self.model.get_weights())
    
    def _build_model(self, state_size, action_size):
        """
        Build the DQN neural network model.
        构建 DQN 神经网络模型。
        """
        model = models.Sequential()
        model.add(layers.Dense(64, input_dim=state_size, activation='relu'))
        model.add(layers.Dense(64, activation='relu'))
        model.add(layers.Dense(action_size, activation='linear'))
        model.compile(loss='mse', optimizer=optimizers.Adam(learning_rate=self.learning_rate))
        return model
    
    def _generate_state(self, workload, current_indexes):
        """
        Generate state representation for the current index configuration.
        为当前索引配置生成状态表示。
        
        State includes:
        1. Workload characteristics (number of queries, query types, etc.)
        2. Current index configuration (binary vector indicating which indexes are selected)
        3. Resource usage (current index size, remaining budget)
        """
        # Workload features
        num_queries = len(workload.queries)
        
        # Calculate average number of tables per query
        tables_per_query = []
        for query in workload.queries:
            tables = set()
            for column in query.columns:
                tables.add(column.table)
            tables_per_query.append(len(tables))
        avg_query_tables = np.mean(tables_per_query)
        
        # Calculate average number of columns per query
        avg_query_columns = np.mean([len(query.columns) for query in workload.queries])
        
        # Index configuration vector (one-hot encoding)
        index_vector = [1 if idx in current_indexes else 0 for idx in self.potential_indexes]
        
        # Resource usage
        current_size = sum(idx.estimated_size or 0 for idx in current_indexes)
        remaining_budget = max(0, self.budget_MB - current_size)
        num_indexes = len(current_indexes)
        
        # Combine all features into state vector
        state = [
            num_queries,
            avg_query_tables,
            avg_query_columns,
            current_size,
            remaining_budget,
            num_indexes
        ] + index_vector
        
        return np.array(state)
    
    def _get_state_size(self):
        """
        Calculate the size of the state vector.
        计算状态向量的大小。
        """
        # Base features + one-hot encoding of potential indexes
        return 6 + self.num_potential_indexes
    
    def _get_action_size(self):
        """
        Calculate the size of the action space.
        计算动作空间的大小。
        
        Actions:
        0: Do nothing (end episode)
        1..N: Add potential index N
        N+1..2N: Remove index N (if exists)
        """
        return 1 + 2 * self.num_potential_indexes
    
    def _select_action(self, state, current_indexes):
        """
        Select an action using epsilon-greedy policy.
        使用 epsilon-greedy 策略选择动作。
        """
        # Exploration: random action
        if np.random.rand() <= self.epsilon:
            return random.randrange(self._get_action_size())
        
        # Exploitation: best action from model
        act_values = self.model.predict(state.reshape(1, -1), verbose=0)
        return np.argmax(act_values[0])
    
    def _execute_action(self, action, current_indexes):
        """
        Execute the selected action and return new index set.
        执行选定的动作并返回新的索引集。
        """
        new_indexes = current_indexes.copy()
        action_result = "invalid"
        
        # Action 0: Do nothing
        if action == 0:
            action_result = "nothing"
        
        # Actions 1..N: Add index
        elif 1 <= action <= self.num_potential_indexes:
            index_to_add = self.potential_indexes[action - 1]
            if index_to_add not in new_indexes:
                # Check budget constraints
                current_size = sum(idx.estimated_size or 0 for idx in new_indexes)
                new_size = current_size + (index_to_add.estimated_size or 0)
                
                if new_size <= self.budget_MB and len(new_indexes) < self.max_indexes:
                    new_indexes.add(index_to_add)
                    action_result = "add_success"
                else:
                    action_result = "add_failed"
        
        # Actions N+1..2N: Remove index
        elif self.num_potential_indexes + 1 <= action <= 2 * self.num_potential_indexes:
            index_to_remove = self.potential_indexes[action - self.num_potential_indexes - 1]
            if index_to_remove in new_indexes:
                new_indexes.remove(index_to_remove)
                action_result = "remove_success"
            else:
                action_result = "remove_failed"
        
        return new_indexes, action_result
    
    def _calculate_reward(self, initial_cost, new_cost, action_result):
        """
        Calculate reward based on cost improvement and action result.
        根据成本改进和动作结果计算奖励。
        """
        # Base reward: cost reduction
        cost_reduction = initial_cost - new_cost
        reward = cost_reduction / initial_cost * 100  # Normalize reward
        
        # Action result penalties/rewards
        if action_result == "add_failed" or action_result == "remove_failed":
            reward -= 5  # Penalty for invalid actions
        elif action_result == "nothing":
            reward += 0  # No penalty for ending episode
        
        return reward
    
    def _check_done(self, current_indexes, episode):
        """
        Check if the episode should end.
        检查 episode 是否应该结束。
        """
        # End episode if maximum indexes reached
        if len(current_indexes) >= self.max_indexes:
            return True
        
        # End episode with small probability to encourage exploration
        if np.random.rand() < 0.1:
            return True
        
        return False
    
    def _remember(self, state, action, reward, next_state, done):
        """
        Store experience in replay memory.
        将经验存储在回放内存中。
        """
        self.memory.append((state, action, reward, next_state, done))
    
    def _replay(self):
        """
        Train the DQN model using experience replay.
        使用经验回放训练 DQN 模型。
        """
        if len(self.memory) < self.batch_size:
            return
        
        # Sample a batch from memory
        batch = random.sample(self.memory, self.batch_size)
        
        # Prepare batch data
        states = np.array([experience[0] for experience in batch])
        actions = np.array([experience[1] for experience in batch])
        rewards = np.array([experience[2] for experience in batch])
        next_states = np.array([experience[3] for experience in batch])
        dones = np.array([experience[4] for experience in batch])
        
        # Get Q values for current states
        current_qs = self.model.predict(states, verbose=0)
        
        # Get Q values for next states from target model
        next_qs = self.target_model.predict(next_states, verbose=0)
        
        # Update Q values for current states
        for i in range(self.batch_size):
            if dones[i]:
                current_qs[i][actions[i]] = rewards[i]
            else:
                current_qs[i][actions[i]] = rewards[i] + self.gamma * np.max(next_qs[i])
        
        # Train model
        self.model.fit(states, current_qs, batch_size=self.batch_size, verbose=0)
        self.training_step += 1
    
    def _update_target_model(self):
        """
        Update the target model weights from the main model.
        从主模型更新目标模型权重。
        """
        if self.training_step % self.update_target_every == 0:
            self.target_model.set_weights(self.model.get_weights())
