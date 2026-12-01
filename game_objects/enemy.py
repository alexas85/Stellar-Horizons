# game_objects/enemy.py
import pygame
import math
import random
from config import SHIP_ACCELERATION, SHIP_FRICTION, GAME_SPEED
from game_objects.bullet import Bullet
from game_objects.amoeba import SpaceAmoeba



class ScoutShip:
    # Спрайт пули — устанавливается из main.py
    bullet_sprite = None

    @classmethod
    def set_bullet_sprite(cls, sprite):
        cls.bullet_sprite = sprite

    def __init__(self, x, y, idle_sprite, movement_sprites, sector_x, sector_y, room_width, room_height):
        self.x = x
        self.y = y
        self.angle = 0.0
        self.velocity = pygame.math.Vector2(0, 0)
        self.angular_velocity = 0.0

        # Физика
        self.max_angular_velocity = 4.0  # быстрее поворачивается
        self.turn_acceleration = 0.35  # резче начинает поворот
        self.max_speed = 6.0

        # Спрайты
        self.idle_sprite = idle_sprite
        self.movement_sprites = movement_sprites
        self.original_image = idle_sprite

        # Состояние патруля
        self.state = 'PICK_NEW'
        self.target_pos = None
        self.loiter_timer = 0
        self.loiter_duration = 2500  # мс

        # Сила отскока астероидов
        self.collision_force = 8.0
        # Здоровье и уничтожение
        self.hp = 50
        self.is_destroyed = False
        self.physics_active = True
        self.destroyed_sprite = None
        self.combat_target = None

        # --- БОЙ С АМЁБОЙ (разведчик атакует амёбу) ---
        self.bullets = []
        self.fire_cooldown = 0
        self.cooldown_time = 550          # мс между выстрелами
        self.amoeba_target = None          # текущая амёба
        self.amoeba_detect_range = 450     # дистанция обнаружения амёбы
        self.amoeba_approach_dist = 300    # разворачиваемся в 2 раза раньше, чтобы не лететь амёбе в пасть
        self.amoeba_retreat_dist = 400     # отступаем на эту дистанцию
        self.amoeba_retreating = False     # True = фаза отступления
        # Разведчик улетает, если амёба стоит в пучке астероидов
        self.amoeba_cluster_ast_range = 220  # радиус «пучка» вокруг амёбы
        self.amoeba_cluster_min = 5          # столько астероидов рядом = пучок
        self.amoeba_fleeing = False          # True = развернулся и улетает
        self.amoeba_flee_timer = 0           # мс, пока лететь прочь

        # Облёт препятствий
        self.obstacle_scan_range = 450  # видит астероиды дальше
        self.avoidance_angle = 60
        self.avoidance_direction = 1
        self.avoidance_decay = 0.90  # быстрее возвращается к курсу после обхода

        # Границы комнаты — абсолютные мировые координаты
        self.room_left = sector_x * room_width
        self.room_right = (sector_x + 1) * room_width
        self.room_top = sector_y * room_height
        self.room_bottom = (sector_y + 1) * room_height

        # Анимация
        self.animation_index = 0
        self.animation_timer = 0
        self.is_thrusting = False


        # Ссылка на сектор — для проверки коллизий с астероидами
        self.sector = None

        self.collided_this_frame = False   # флаг столкновения с астероидом


        self._update_rect()

    def set_sector(self, sector):
        """Привязывает сектор, чтобы разведчик видел астероиды."""
        self.sector = sector

    def apply_impulse_to(self, obj, force):
        """Толкает астероид от разведчика."""
        dx = obj.x - self.x
        dy = obj.y - self.y
        length = math.hypot(dx, dy)
        if length == 0:
            return
        dx /= length
        dy /= length
        obj.apply_knockback(dx * force, dy * force)

    def _check_obstacles_ahead(self):
        """Проверяет астероиды на пути и задаёт угол уклонения."""
        if self.sector is None or not hasattr(self.sector, 'asteroids'):
            return

        if not self.sector.asteroids:
            return

        # Текущий вектор направления движения
        rad = math.radians(self.angle)
        dir_x = math.cos(rad)
        dir_y = math.sin(rad)

        closest_dist = self.obstacle_scan_range
        closest_obstacle = None
        closest_side = 1  # по умолчанию уклоняемся вправо

        for ast in self.sector.asteroids:
            if ast.marked_for_removal:
                continue

            dx = ast.x - self.x
            dy = ast.y - self.y
            dist = math.hypot(dx, dy)

            if dist > self.obstacle_scan_range or dist < 1:
                continue

            # Проекция вектора «к астероиду» на вектор направления корабля
            forward_proj = dx * dir_x + dy * dir_y

            # Астероид позади — пропускаем
            if forward_proj < 0:
                continue

            # Боковое отклонение (перпендикуляр к курсу)
            perp_x = -dir_y
            perp_y = dir_x
            side_offset = dx * perp_x + dy * perp_y

            # Радиус астероида (приблизительно по размеру rect)
            ast_radius = max(ast.rect.width, ast.rect.height) / 2 if hasattr(ast, 'rect') else 20

            # «Коридор» — если астероид в пределах коридора впереди
            if abs(side_offset) < ast_radius + 50:
                if forward_proj < closest_dist:
                    closest_dist = forward_proj
                    closest_obstacle = ast
                    # Выбираем сторону уклонения: туда, где астероид меньше мешает
                    closest_side = -1 if side_offset > 0 else 1

        if closest_obstacle is not None:
            # Чем ближе астероид, тем сильнее уклонение
            urgency = 1.0 - (closest_dist / self.obstacle_scan_range)
            self.avoidance_angle = closest_side * urgency * 90  # до 90° отклонения
            self.avoidance_direction = closest_side
        else:
            # Постепенно возвращаемся к курсу
            self.avoidance_angle *= self.avoidance_decay
            if abs(self.avoidance_angle) < 0.5:
                self.avoidance_angle = 0



    def _update_rect(self):
        w = self.original_image.get_width()
        h = self.original_image.get_height()
        self.rect = pygame.Rect(0, 0, w, h)
        self.rect.center = (int(self.x), int(self.y))

    def pick_new_target(self):
        """Выбирает новую точку патрулирования в пределах комнаты."""
        margin = 400
        min_dist = 500

        for _ in range(20):  # максимум 20 попыток
            tx = random.randint(self.room_left + margin, self.room_right - margin)
            ty = random.randint(self.room_top + margin, self.room_bottom - margin)
            dist_sq = (tx - self.x) ** 2 + (ty - self.y) ** 2
            if dist_sq >= min_dist ** 2:
                self.target_pos = pygame.math.Vector2(tx, ty)
                self.state = 'SEEK'
                return

        # Если не нашли — берём любую точку
        tx = random.randint(self.room_left + margin, self.room_right - margin)
        ty = random.randint(self.room_top + margin, self.room_bottom - margin)
        self.target_pos = pygame.math.Vector2(tx, ty)
        self.state = 'SEEK'

    def rotate_towards(self, target_angle):
        """Плавный поворот к целевому углу."""
        diff = target_angle - self.angle
        while diff > 180:
            diff -= 360
        while diff < -180:
            diff += 360

        target_angular = math.copysign(self.max_angular_velocity, diff)

        if abs(self.angular_velocity - target_angular) < self.turn_acceleration:
            self.angular_velocity = target_angular
        else:
            if self.angular_velocity < target_angular:
                self.angular_velocity += self.turn_acceleration
            else:
                self.angular_velocity -= self.turn_acceleration

    def update(self, dt_ms=0, target=None):
        self.collided_this_frame = False
        if self.is_destroyed:
            self._drift_destroyed()
            return

        # --- Обнаружение амёбы: если амёба рядом (или атакует этот разведчик
        # или его соседей) — разведчик берёт её на прицел и вступает в бой. ---
        self._acquire_amoeba_target()
        if self.amoeba_target is not None:
            self._update_amoeba_combat()
            return
        # ... остальной код

        if self.state == 'PICK_NEW':
            # Уже выпущенные пули (от боя с амёбой) должны продолжать лететь
            # и истечь, а не замереть на месте.
            self._update_bullets(None)
            self.pick_new_target()
            return

        target_angle = 0.0
        dist_to_target = 99999.0

        if self.target_pos is not None:
            dx = self.target_pos.x - self.x
            dy = self.target_pos.y - self.y
            dist_to_target = math.hypot(dx, dy)
            target_angle = math.degrees(math.atan2(dy, dx))

        if self.state == 'SEEK':
            self._check_obstacles_ahead()
            effective_angle = target_angle + self.avoidance_angle
            self.rotate_towards(effective_angle)
            rad = math.radians(self.angle)
            direction = pygame.math.Vector2(math.cos(rad), math.sin(rad))
            self.velocity += direction * (SHIP_ACCELERATION * GAME_SPEED)
            if self.velocity.length() > self.max_speed:
                self.velocity.scale_to_length(self.max_speed)
            self.is_thrusting = True

            if dist_to_target < 120:
                self.state = 'ARRIVE'

        elif self.state == 'ARRIVE':
            self._check_obstacles_ahead()
            effective_angle = target_angle + self.avoidance_angle
            self.rotate_towards(effective_angle)
            self.is_thrusting = False

            if self.velocity.length() < 0.5 or dist_to_target < 60:
                self.state = 'LOITER'
                self.loiter_timer = pygame.time.get_ticks()


        elif self.state == 'LOITER':
            self.is_thrusting = False
            rand_turn = random.uniform(-0.8, 0.8)
            self.rotate_towards(self.angle + rand_turn)

            now = pygame.time.get_ticks()
            if now - self.loiter_timer >= self.loiter_duration:
                self.state = 'PICK_NEW'

        # Трение
        self.velocity *= SHIP_FRICTION
        self.angular_velocity *= 0.95
        if abs(self.angular_velocity) < 0.01:
            self.angular_velocity = 0.0

        # Движение
        self.x += self.velocity.x
        self.y += self.velocity.y

        # --- ОТСКОКИ ОТ АСТЕРОИДОВ ---
        if self.sector is not None and hasattr(self.sector, 'asteroids'):
            scout_rect = pygame.Rect(0, 0, self.rect.width, self.rect.height)
            scout_rect.center = (int(self.x), int(self.y))

            for ast in self.sector.asteroids:
                if ast.marked_for_removal:
                    continue
                if scout_rect.colliderect(ast.rect):
                    # Столкновение: обнуляем скорость, толкаем астероид
                    self.velocity = pygame.math.Vector2(0, 0)
                    self.is_thrusting = False
                    self.apply_impulse_to(ast, self.collision_force)
                    self.collided_this_frame = True
                    # Путь заблокирован — выбираем новую точку
                    self.state = 'PICK_NEW'
                    break

        # Ограничение по комнате
        self.x = max(self.room_left, min(self.x, self.room_right))
        self.y = max(self.room_top, min(self.y, self.room_bottom))

        # Угол
        self.angle += self.angular_velocity
        if self.angle > 360:
            self.angle -= 360
        elif self.angle < 0:
            self.angle += 360

        self._update_animation()
        self._update_rect()
        # Пули (если остались после боя с амёбой) должны продолжать лететь
        # и истечь, а не замереть на месте.
        self._update_bullets(None)

    def _acquire_amoeba_target(self):
        """Ищет амёбу в пределах радиуса обнаружения. Разведчик атакует амёбу,
        которая напала на него или его соседей, а также любую амёбу поблизости."""
        if self.amoeba_target is not None:
            # уже в бою — проверяем, жива ли амёба
            amoeba = self.amoeba_target
            if getattr(amoeba, 'fully_destroyed', False) or amoeba.death_state != "ALIVE":
                self.amoeba_target = None
                self.amoeba_retreating = False
            return

        if self.sector is None or not hasattr(self.sector, 'objects'):
            return

        nearest = None
        nearest_d = self.amoeba_detect_range ** 2
        for obj in self.sector.objects:
            if not isinstance(obj, SpaceAmoeba):
                continue
            if getattr(obj, 'fully_destroyed', False) or obj.death_state != "ALIVE":
                continue
            # Амёба атакует этот разведчик или его соседей — агрессивно берём на прицел
            amoeba_targets = getattr(obj, 'current_target', None)
            hunting_us = (amoeba_targets is self)
            if hunting_us:
                d = 0.0
            else:
                dx = obj.x - self.x
                dy = obj.y - self.y
                d = dx * dx + dy * dy
            # Проверяем, не атакует ли амёба соседнего разведчика
            if not hunting_us and obj.current_target is not None and hasattr(obj.current_target, 'amoeba_detect_range'):
                neighbor_scout = obj.current_target
                if isinstance(neighbor_scout, ScoutShip) and neighbor_scout is not self:
                    hunting_us = True
                    d = 0.0
            if hunting_us or d < nearest_d:
                nearest_d = d
                nearest = obj

        if nearest is not None:
            self.amoeba_target = nearest
            self.amoeba_retreating = False

    def shoot(self, target_x, target_y):
        """Стреляет пулей в сторону цели (амёбы)."""
        if self.bullet_sprite is None:
            return
        now = pygame.time.get_ticks()
        if now < self.fire_cooldown:
            return
        self.fire_cooldown = now + self.cooldown_time
        angle = math.degrees(math.atan2(target_y - self.y, target_x - self.x))
        new_bullet = Bullet(
            x=self.x, y=self.y,
            angle=angle,
            speed=8.0,
            max_distance=450,
            base_velocity=self.velocity
        )
        new_bullet.set_sprite(self.bullet_sprite)
        new_bullet.damage = 6
        self.bullets.append(new_bullet)

    def _update_bullets(self, target):
        """Обновляет пули разведчика, проверяет попадание в амёбу."""
        if not self.bullets:
            return
        for b in self.bullets[:]:
            b.update()
            hit = False
            if target is not None:
                tr = pygame.Rect(0, 0, target.rect.width, target.rect.height)
                tr.center = (int(target.x), int(target.y))
                if b.rect.colliderect(tr):
                    target.take_damage(b.damage)
                    hit = True
            if hit or not b.is_active():
                self.bullets.remove(b)

    def _is_amoeba_in_cluster(self, amoeba):
        """True, если вокруг амёбы много астероидов (она в пучке)."""
        if self.sector is None or not hasattr(self.sector, 'asteroids'):
            return False
        count = 0
        r2 = self.amoeba_cluster_ast_range ** 2
        for ast in self.sector.asteroids:
            if getattr(ast, 'marked_for_removal', False):
                continue
            dx = ast.x - amoeba.x
            dy = ast.y - amoeba.y
            if dx * dx + dy * dy <= r2:
                count += 1
                if count >= self.amoeba_cluster_min:
                    return True
        return False

    def _update_amoeba_combat(self):
        """Боевой манёвр против амёбы: подлёт → стрельба → разворот на близкой
        дистанции → отход на 400px → возврат, пока амёба не уничтожена."""
        amoeba = self.amoeba_target
        if amoeba is None:
            self._amoeba_combat_done()
            return
        if getattr(amoeba, 'fully_destroyed', False) or amoeba.death_state != "ALIVE":
            # Амёба уничтожена: выпущенные пули должны продолжить лететь
            # и истечь (а не замереть на месте), поэтому обновляем их без цели.
            self._update_bullets(None)
            self.amoeba_target = None
            self.amoeba_retreating = False
            self.state = 'PICK_NEW'
            return

        dx = amoeba.x - self.x
        dy = amoeba.y - self.y
        dist = math.hypot(dx, dy)
        target_angle = math.degrees(math.atan2(dy, dx))

        # Амёба в пучке астероидов — разведчик разворачивается и улетает в сторону
        if self._is_amoeba_in_cluster(amoeba):
            self.amoeba_fleeing = True
            self.amoeba_flee_timer = 1800  # улетаем на ~1.8 с
            self.amoeba_retreating = False

        if self.amoeba_fleeing:
            # Летим прочь от амёбы (~в сторону от неё), не стреляя
            flee_angle = math.degrees(math.atan2(-dy, -dx))
            self.rotate_towards(flee_angle)
            rad = math.radians(self.angle)
            direction = pygame.math.Vector2(math.cos(rad), math.sin(rad))
            self.velocity += direction * (SHIP_ACCELERATION * GAME_SPEED)
            if self.velocity.length() > self.max_speed:
                self.velocity.scale_to_length(self.max_speed)
            self.is_thrusting = True
            self.amoeba_flee_timer -= 16
            if self.amoeba_flee_timer <= 0:
                self.amoeba_fleeing = False
                self.amoeba_target = None
                self.state = 'PICK_NEW'
        elif not self.amoeba_retreating:
            # Фаза атаки: летим к амёбе, стреляя. На близкой дистанции
            # разворачиваемся и отходим.
            # Стреляем, только если нос корабля повёрнут на цель (как у игрока).
            angle_diff = target_angle - self.angle
            while angle_diff > 180:
                angle_diff -= 360
            while angle_diff < -180:
                angle_diff += 360
            if abs(angle_diff) < 30:
                self.shoot(amoeba.x, amoeba.y)
            self.rotate_towards(target_angle)
            rad = math.radians(self.angle)
            direction = pygame.math.Vector2(math.cos(rad), math.sin(rad))
            self.velocity += direction * (SHIP_ACCELERATION * GAME_SPEED)
            if self.velocity.length() > self.max_speed:
                self.velocity.scale_to_length(self.max_speed)
            self.is_thrusting = True
            if dist <= self.amoeba_approach_dist:
                self.amoeba_retreating = True
        elif self.amoeba_retreating:
            # Фаза отступления: летим прочь от амёбы, пока не удалимся на 400px,
            # затем снова атакуем.
            if dist >= self.amoeba_retreat_dist:
                self.amoeba_retreating = False
            retreat_angle = math.degrees(math.atan2(-dy, -dx))
            self.rotate_towards(retreat_angle)
            rad = math.radians(self.angle)
            direction = pygame.math.Vector2(math.cos(rad), math.sin(rad))
            self.velocity += direction * (SHIP_ACCELERATION * GAME_SPEED)
            if self.velocity.length() > self.max_speed:
                self.velocity.scale_to_length(self.max_speed)
            self.is_thrusting = True
        else:
            # Фаза атаки: летим к амёбе, стреляя. На близкой дистанции
            # разворачиваемся и отходим.
            self.rotate_towards(target_angle)
            rad = math.radians(self.angle)
            direction = pygame.math.Vector2(math.cos(rad), math.sin(rad))
            self.velocity += direction * (SHIP_ACCELERATION * GAME_SPEED)
            if self.velocity.length() > self.max_speed:
                self.velocity.scale_to_length(self.max_speed)
            self.is_thrusting = True
            if dist <= self.amoeba_approach_dist:
                self.amoeba_retreating = True

        # Трение и движение
        self.velocity *= SHIP_FRICTION
        self.angular_velocity *= 0.95
        if abs(self.angular_velocity) < 0.01:
            self.angular_velocity = 0.0
        self.x += self.velocity.x
        self.y += self.velocity.y

        # Облёт астероидов в бою
        if self.sector is not None and hasattr(self.sector, 'asteroids'):
            scout_rect = pygame.Rect(0, 0, self.rect.width, self.rect.height)
            scout_rect.center = (int(self.x), int(self.y))
            for ast in self.sector.asteroids:
                if ast.marked_for_removal:
                    continue
                if scout_rect.colliderect(ast.rect):
                    self.velocity = pygame.math.Vector2(0, 0)
                    self.apply_impulse_to(ast, self.collision_force)
                    self.collided_this_frame = True
                    break

        # Границы комнаты
        self.x = max(self.room_left, min(self.x, self.room_right))
        self.y = max(self.room_top, min(self.y, self.room_bottom))

        self.angle += self.angular_velocity
        if self.angle > 360:
            self.angle -= 360
        elif self.angle < 0:
            self.angle += 360

        self._update_bullets(amoeba)
        self._update_animation()
        self._update_rect()

    def _amoeba_combat_done(self):
        self.amoeba_target = None
        self.amoeba_retreating = False

    def _update_animation(self):
        STOP_THRESHOLD = 0.15
        speed = self.velocity.length()

        if speed < STOP_THRESHOLD:
            self.is_thrusting = False

        if self.is_thrusting and speed >= STOP_THRESHOLD and self.movement_sprites:
            self.animation_timer += 1
            if self.animation_timer >= 4:
                self.animation_index = (self.animation_index + 1) % len(self.movement_sprites)
                self.animation_timer = 0
            self.original_image = self.movement_sprites[self.animation_index]
        else:
            self.is_thrusting = False
            self.original_image = self.idle_sprite
            self.animation_index = 0
            self.animation_timer = 0

    def draw(self, surface, camera):
        """Рисует корабль. Принимает как Rect, так и кортеж (x, y)."""
        if isinstance(camera, tuple):
            cam_x, cam_y = camera
        else:
            cam_x, cam_y = camera.x, camera.y

        draw_x = self.x - cam_x
        draw_y = self.y - cam_y

        rotated = pygame.transform.rotate(self.original_image, -self.angle)
        rect = rotated.get_rect(center=(int(draw_x), int(draw_y)))
        surface.blit(rotated, rect)
        # Пули разведчика (бой с амёбой)
        for b in self.bullets:
            b.draw(surface, camera)

    def set_destroyed_sprite(self, sprite):
        self.destroyed_sprite = sprite

    def take_damage(self, amount):
        if self.is_destroyed:
            return
        self.hp -= amount
        if self.hp <= 0:
            self.is_destroyed = True
            self.state = 'DESTROYED'
            self.is_thrusting = False
            self.combat_target = None
            if self.destroyed_sprite:
                self.idle_sprite = self.destroyed_sprite
                self.movement_sprites = [self.destroyed_sprite]
                self.original_image = self.destroyed_sprite

    def _drift_destroyed(self):
        """Дрейф уничтоженного корабля с сохранением коллизий с астероидами."""
        self.velocity *= SHIP_FRICTION
        self.angular_velocity *= 0.95
        if abs(self.angular_velocity) < 0.01:
            self.angular_velocity = 0.0
        self.x += self.velocity.x
        self.y += self.velocity.y
        self.x = max(self.room_left, min(self.x, self.room_right))
        self.y = max(self.room_top, min(self.y, self.room_bottom))
        self.angle += self.angular_velocity
        if self.angle > 360:
            self.angle -= 360
        elif self.angle < 0:
            self.angle += 360

        # --- КОЛЛИЗИИ С АСТЕРОИДАМИ (работают даже после уничтожения) ---
        if self.sector is not None and hasattr(self.sector, 'asteroids'):
            scout_rect = pygame.Rect(0, 0, self.rect.width, self.rect.height)
            scout_rect.center = (int(self.x), int(self.y))

            for ast in self.sector.asteroids:
                if ast.marked_for_removal:
                    continue
                if scout_rect.colliderect(ast.rect):
                    self.collided_this_frame = True
                    # Уничтоженный корабль всё ещё толкает астероиды
                    self.apply_impulse_to(ast, self.collision_force)
                    # И получает отскок сам
                    dx = ast.x - self.x
                    dy = ast.y - self.y
                    dist = math.hypot(dx, dy)
                    if dist > 0:
                        self.velocity.x -= (dx / dist) * 2.0
                        self.velocity.y -= (dy / dist) * 2.0
                    break

        self._update_animation()
        self._update_rect()


class DestroyerShip(ScoutShip):
    """Истребитель — патрулирует, а при сближении игрока — преследует и стреляет."""

    # Спрайт пули — устанавливается из main.py
    bullet_sprite = None

    @classmethod
    def set_bullet_sprite(cls, sprite):
        cls.bullet_sprite = sprite

    def __init__(self, x, y, idle_sprite, movement_sprites, sector_x, sector_y, room_width, room_height):
        super().__init__(x, y, idle_sprite, movement_sprites, sector_x, sector_y, room_width, room_height)

        # Перенастройка физики
        self.max_speed = 7.5
        self.max_angular_velocity = 3.5
        self.turn_acceleration = 0.3
        self.loiter_duration = 1200
        self.collision_force = 14.0


        # Боевые параметры
        self.detect_range = 600      # дистанция обнаружения игрока
        self.keep_distance = 160     # желаемая дистанция боя (ближе не подлетает)
        self.strafe_side = 1         # направление крена в бою (1 = вправо, -1 = влево)
        self._next_strafe_change = 0 # время смены направления крена
        self.fire_cooldown = 0
        self.cooldown_time = 400    # мс между выстрелами
        self.bullets = []
        self.combat_target = None
        self.hp = 100  # истребитель прочнее разведчика


    def shoot(self):
        """Стреляет пулю в текущем направлении носа корабля."""
        if self.bullet_sprite is None:
            return

        current_time = pygame.time.get_ticks()
        if self.fire_cooldown > 0 and current_time < self.fire_cooldown:
            return

        new_bullet = Bullet(
            x=self.x,
            y=self.y,
            angle=self.angle,
            speed=10,
            max_distance=400,
            base_velocity=self.velocity
        )
        new_bullet.set_sprite(self.bullet_sprite)
        self.bullets.append(new_bullet)
        self.fire_cooldown = current_time + self.cooldown_time

    def update(self, dt_ms=0, target=None):
        """Обновление с боевой логикой. target — объект игрока (или None)."""
        self.collided_this_frame = False
        if self.is_destroyed:
            self._drift_destroyed()
            return

        # Проверка: виден ли игрок?
        if target is not None:
            dx = target.x - self.x
            dy = target.y - self.y
            dist = math.hypot(dx, dy)

            if dist <= self.detect_range:
                self.state = 'COMBAT'
                self.combat_target = target
            elif self.state == 'COMBAT':
                # Игрок убежал — возвращаемся к патрулю
                self.state = 'PICK_NEW'
                self.combat_target = None

        # Боевой режим — своя логика, не вызываем родительский update
        if self.state == 'COMBAT' and self.combat_target is not None:
            self._update_combat()
            self._update_animation()
            self._update_rect()
            return

        # Обычный патруль — родительская логика
        super().update(dt_ms)

    def _update_combat(self):
        """Логика боя: преследование, удержание дистанции, стрельба."""
        target = self.combat_target
        dx = target.x - self.x
        dy = target.y - self.y
        dist = math.hypot(dx, dy)

        # Угол к игроку
        target_angle = math.degrees(math.atan2(dy, dx))
        self.rotate_towards(target_angle)

        # Движение: если далеко — ускоряемся к игроку, на дистанции боя —
        # крен (страйф вправо/влево), если игрок слишком близко — отходим назад.
        now = pygame.time.get_ticks()
        if now > self._next_strafe_change:
            # Меняем направление крена раз в 1.2–2.4 с (случайно)
            self.strafe_side = random.choice([1, -1])
            self._next_strafe_change = now + random.randint(1200, 2400)

        # Крен-вектор — боковое движение поперёк курса на игрока
        forward_rad = math.radians(self.angle)
        forward = pygame.math.Vector2(math.cos(forward_rad), math.sin(forward_rad))
        strafe = pygame.math.Vector2(-forward.y, forward.x) * self.strafe_side

        # Прямая к игроку (для оценки «слишком близко» независимо от угла носа)
        to_player_rad = math.radians(math.degrees(math.atan2(dy, dx)))
        to_player = pygame.math.Vector2(math.cos(to_player_rad), math.sin(to_player_rad))

        accel = SHIP_ACCELERATION * GAME_SPEED
        if dist > self.keep_distance + 30:
            # Далеко — летим к игроку, слегка смещаясь вбок
            self.velocity += forward * accel
            self.velocity += strafe * accel * 0.5
            self.is_thrusting = True
        elif dist < self.keep_distance - 25:
            # Слишком близко — отходим назад от игрока, сдвигаясь вбок
            self.velocity += to_player * -accel
            self.velocity += strafe * accel * 0.6
            self.is_thrusting = True
        else:
            # На дистанции боя — только крен вправо/влево, сохраняя позицию
            self.velocity += strafe * accel * 0.7
            self.is_thrusting = True

        if self.velocity.length() > self.max_speed:
            self.velocity.scale_to_length(self.max_speed)

        # Трение
        self.velocity *= SHIP_FRICTION
        self.angular_velocity *= 0.95
        if abs(self.angular_velocity) < 0.01:
            self.angular_velocity = 0.0

        # Движение
        self.x += self.velocity.x
        self.y += self.velocity.y

        # Ограничение по комнате
        self.x = max(self.room_left, min(self.x, self.room_right))
        self.y = max(self.room_top, min(self.y, self.room_bottom))

        # Угол
        self.angle += self.angular_velocity
        if self.angle > 360:
            self.angle -= 360
        elif self.angle < 0:
            self.angle += 360

        # Стрельба (с проверкой, что нос направлен примерно к игроку)
        angle_diff = target_angle - self.angle
        while angle_diff > 180:
            angle_diff -= 360
        while angle_diff < -180:
            angle_diff += 360
        if abs(angle_diff) < 30:  # стреляем только если нос смотрит на игрока
            self.shoot()

        # Отскоки от астероидов
        if self.sector is not None and hasattr(self.sector, 'asteroids'):
            scout_rect = pygame.Rect(0, 0, self.rect.width, self.rect.height)
            scout_rect.center = (int(self.x), int(self.y))

            for ast in self.sector.asteroids:
                if ast.marked_for_removal:
                    continue
                if scout_rect.colliderect(ast.rect):
                    self.collided_this_frame = True
                    self.velocity = pygame.math.Vector2(0, 0)
                    self.is_thrusting = False
                    self.apply_impulse_to(ast, self.collision_force)
                    # Удар об астероид во время манёвра — теряем HP
                    # (урон зависит от размера астероида)
                    ast_px = getattr(ast, 'size_px', 32)
                    impact_damage = max(3, ast_px // 3)
                    self.take_damage(impact_damage)
                    print(f"[ENEMY] Истребитель ударился об астероид: -{impact_damage} HP, осталось {self.hp}")
                    break
