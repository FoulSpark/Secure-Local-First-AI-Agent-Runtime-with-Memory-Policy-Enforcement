import tkinter as tk

class CalculatorApp:
    def __init__(self, master):
        self.master = master
        master.title("Calculator")
        master.resizable(False, False) # Keep it small and direct, avoid resizing complexities

        self.expression = ""
        self.input_text = tk.StringVar()

        # Display entry
        self.input_frame = tk.Frame(master, width=310, height=50, bd=0, highlightbackground="black", highlightcolor="black", highlightthickness=1)
        self.input_frame.pack(side=tk.TOP)

        self.input_field = tk.Entry(self.input_frame, font=('arial', 18, 'bold'), textvariable=self.input_text, width=20, bg="#eee", bd=0, justify=tk.RIGHT)
        self.input_field.grid(row=0, column=0, ipady=10) # ipady makes the field taller

        self.input_field.pack(ipady=10) # pack it, no need for grid inside a frame with one widget

        # Buttons frame
        self.btns_frame = tk.Frame(master, width=310, height=270, bg="grey")
        self.btns_frame.pack()

        # Row 1
        self.create_button("7", 1, 0)
        self.create_button("8", 1, 1)
        self.create_button("9", 1, 2)
        self.create_button("/", 1, 3)

        # Row 2
        self.create_button("4", 2, 0)
        self.create_button("5", 2, 1)
        self.create_button("6", 2, 2)
        self.create_button("*", 2, 3)

        # Row 3
        self.create_button("1", 3, 0)
        self.create_button("2", 3, 1)
        self.create_button("3", 3, 2)
        self.create_button("-", 3, 3)

        # Row 4
        self.create_button("C", 4, 0)
        self.create_button("0", 4, 1)
        self.create_button("=", 4, 2)
        self.create_button("+", 4, 3)

    def create_button(self, text, row, col):
        if text == "=":
            button = tk.Button(self.btns_frame, text=text, fg="black", width=10, height=3, bd=0, bg="#eee", cursor="hand2", command=self.btn_equal)
        elif text == "C":
            button = tk.Button(self.btns_frame, text=text, fg="black", width=10, height=3, bd=0, bg="#eee", cursor="hand2", command=self.btn_clear)
        else:
            button = tk.Button(self.btns_frame, text=text, fg="black", width=10, height=3, bd=0, bg="#eee", cursor="hand2", command=lambda: self.btn_click(text))
        button.grid(row=row, column=col, padx=1, pady=1)

    def btn_click(self, item):
        self.expression += str(item)
        self.input_text.set(self.expression)

    def btn_clear(self):
        self.expression = ""
        self.input_text.set("")

    def btn_equal(self):
        try:
            result = str(eval(self.expression))
            self.input_text.set(result)
            self.expression = result # Allow continuous calculation
        except (SyntaxError, ZeroDivisionError, TypeError):
            self.input_text.set("Error")
            self.expression = ""

root = tk.Tk()
app = CalculatorApp(root)
root.mainloop()