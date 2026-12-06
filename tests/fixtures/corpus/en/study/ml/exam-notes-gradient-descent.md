# Exam notes: gradient descent

## The idea

Training a model means making the loss small. Gradient descent looks at the slope of the loss and takes a step downhill. The step length is set by the learning rate.

## Three flavors

- **Batch**: uses the whole dataset for every step. The direction is exact, but each step is slow and memory-hungry.
- **Stochastic (SGD)**: uses one example per step. Very fast steps, but noisy, so the loss zigzags.
- **Mini-batch**: uses a small group, such as 32 or 128 examples. The best compromise, and what almost everyone uses.

## Momentum

Momentum keeps part of the previous step, like a ball that has speed. It smooths out the zigzags and helps to roll through flat areas. A typical factor is 0.9.

## Learning-rate schedules

Start with a large step and make it smaller as training goes on.

- **Step decay**: cut the rate by a fixed factor every few epochs.
- **Cosine**: lower the rate smoothly along a half cosine curve until it is close to zero.

## Adam in words

Adam remembers two things for every weight: a running average of its recent gradients (the direction) and a running average of their squares (the size). Weights with large, jumpy gradients get smaller steps, and weights with small gradients get larger ones. It works well with little tuning.

## Vanishing gradients

In a deep network the gradient is multiplied layer after layer. If the factors are below 1, the signal shrinks toward zero and the early layers barely learn. Remedies: ReLU activations, careful weight initialization, normalization layers and skip connections.

## Exam reminder

Be able to say why mini-batch is preferred and what happens when the learning rate is too high (the loss jumps or grows).
