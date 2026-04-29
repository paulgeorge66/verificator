module traffic_ctrl (
    input clk,
    input rst_n,
    input trigger,
    output reg [1:0] state,
    output reg [3:0] count
);
    reg [3:0] timer;
    wire unused_net; 

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            state <= 2'b00;
            timer <= 4'h0;
        end else begin
            case (state)
                2'b00: begin
                    if (trigger) state <= 2'b01;
                end
                2'b01: begin
                    if (timer < 4'hA)
                        timer <= timer + 1'b1;
                    else begin
                        state <= 2'b10;
                        timer <= 4'h0;
                    end
                end
                // Bug: Missing state 2'b10 and 2'b11 in case, and no default
            endcase
            
            if (state == 2'b01)
                count <= timer;
        end
    end
endmodule
